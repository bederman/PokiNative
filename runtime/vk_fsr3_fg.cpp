// AMD FSR 3.1.4 frame interpolation for the Vulkan present path.
#include <float.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include "third_party/fsr3/include/FidelityFX/host/ffx_frameinterpolation.h"
#include "third_party/fsr3/include/FidelityFX/host/backends/vk/ffx_vk.h"
#include "vk_fsr3_fg.h"

extern "C" void rt_log(const char *fmt, ...);

static void log_fsr3_fg(const char *fmt, ...) {
    char b[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(b, sizeof b, fmt, ap);
    va_end(ap);
    if (n > 0) {
        size_t end = (size_t)n < sizeof b ? (size_t)n : sizeof b - 1;
        while (end && (b[end - 1] == '\n' || b[end - 1] == '\r')) b[--end] = 0;
        rt_log("%s", b);
    }
}

static FfxFrameInterpolationContext ctx;
static FfxInterface backend;
static bool have;
static void *scratch;
static uint32_t cur_w, cur_h, cur_ow, cur_oh;
static bool failed;
static FfxCreateBackendContextFunc create_backend_context;
static FfxUInt32 backend_context_id;
static FfxResource shared_dilated_depth;
static FfxResource shared_dilated_motion_vectors;
static FfxResource shared_reconstructed_prev_depth;
static uint64_t frame_id;
static uint64_t successful_dispatches, ready_outputs;

static FfxErrorCode capture_backend_context(FfxInterface *interface, FfxEffect effect,
                                             FfxEffectBindlessConfig *config, FfxUInt32 *context_id) {
    FfxErrorCode e = create_backend_context(interface, effect, config, context_id);
    if (e == FFX_OK) backend_context_id = *context_id;
    return e;
}

static FfxResource resource(VkImage image, VkFormat format, uint32_t w, uint32_t h,
                            VkImageUsageFlags usage, const wchar_t *name, FfxResourceStates state) {
    VkImageCreateInfo ci = {};
    ci.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
    ci.imageType = VK_IMAGE_TYPE_2D;
    ci.format = format;
    ci.extent = {w, h, 1};
    ci.mipLevels = 1;
    ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.tiling = VK_IMAGE_TILING_OPTIMAL;
    ci.usage = usage;
    FfxResourceDescription desc = ffxGetImageResourceDescriptionVK(image, ci);
    return ffxGetResourceVK(reinterpret_cast<void *>(image), desc, name, state);
}

static bool create_shared_resources(void) {
    FfxFrameInterpolationSharedResourceDescriptions descriptions = {};
    FfxErrorCode e = ffxFrameInterpolationGetSharedResourceDescriptions(&ctx, &descriptions);
    if (e != FFX_OK) {
        log_fsr3_fg("[fsr3-fg] shared resource description query failed: %d", (int)e);
        return false;
    }

    struct SharedResource {
        const FfxCreateResourceDescription *description;
        FfxResource *resource;
        const char *name;
    };
    const SharedResource resources[] = {
        {&descriptions.dilatedDepth, &shared_dilated_depth, "dilated depth"},
        {&descriptions.dilatedMotionVectors, &shared_dilated_motion_vectors, "dilated motion vectors"},
        {&descriptions.reconstructedPrevNearestDepth, &shared_reconstructed_prev_depth,
         "reconstructed previous nearest depth"},
    };

    for (const SharedResource &shared : resources) {
        FfxResourceInternal internal = {};
        e = backend.fpCreateResource(&backend, shared.description, backend_context_id, &internal);
        if (e != FFX_OK) {
            log_fsr3_fg("[fsr3-fg] shared resource creation failed (%s): %d", shared.name, (int)e);
            return false;
        }
        *shared.resource = backend.fpGetResource(&backend, internal);
        if (!shared.resource->resource) {
            log_fsr3_fg("[fsr3-fg] shared resource has a null Vulkan image (%s)", shared.name);
            return false;
        }
    }
    return true;
}

void vk_fsr3_fg_destroy(VkDevice dev) {
    if (have) {
        vkDeviceWaitIdle(dev);
        FfxErrorCode e = ffxFrameInterpolationContextDestroy(&ctx);
        if (e != FFX_OK) log_fsr3_fg("[fsr3-fg] context destroy failed: %d", (int)e);
        have = false;
    }
    free(scratch);
    scratch = NULL;
    memset(&backend, 0, sizeof backend);
    cur_w = cur_h = cur_ow = cur_oh = 0;
    frame_id = 0;
    successful_dispatches = ready_outputs = 0;
    failed = false;
    backend_context_id = 0;
    memset(&shared_dilated_depth, 0, sizeof shared_dilated_depth);
    memset(&shared_dilated_motion_vectors, 0, sizeof shared_dilated_motion_vectors);
    memset(&shared_reconstructed_prev_depth, 0, sizeof shared_reconstructed_prev_depth);
}

bool vk_fsr3_fg_record(VkPhysicalDevice phys, VkDevice dev, VkCommandBuffer cmd, const VkFsr3FgFrame *f) {
    if (!f || !f->color || !f->depth || !f->mv || !f->hudless || !f->out ||
        !f->w || !f->h || !f->ow || !f->oh) {
        log_fsr3_fg("[fsr3-fg] frame input is incomplete");
        return false;
    }
    bool sizes = f->w != cur_w || f->h != cur_h || f->ow != cur_ow || f->oh != cur_oh;
    if (failed && !sizes) return false;

    if (!have || sizes) {
        vk_fsr3_fg_destroy(dev);
        cur_w = f->w, cur_h = f->h, cur_ow = f->ow, cur_oh = f->oh;
        failed = true;
        size_t sz = ffxGetScratchMemorySizeVK(phys, 1);
        scratch = calloc(1, sz);
        if (!scratch) {
            log_fsr3_fg("[fsr3-fg] scratch allocation failed");
            return false;
        }
        VkDeviceContext vk = {dev, phys, vkGetDeviceProcAddr};
        FfxDevice ffxDevice = ffxGetDeviceVK(&vk);
        FfxErrorCode e = ffxGetInterfaceVK(&backend, ffxDevice, scratch, sz, 1);
        if (e != FFX_OK) {
            log_fsr3_fg("[fsr3-fg] Vulkan backend interface failed: %d", (int)e);
            return false;
        }
        create_backend_context = backend.fpCreateBackendContext;
        if (!create_backend_context) {
            log_fsr3_fg("[fsr3-fg] Vulkan backend context callback is missing");
            return false;
        }
        backend.fpCreateBackendContext = capture_backend_context;
        FfxFrameInterpolationContextDescription d = {};
        d.flags = FFX_FRAMEINTERPOLATION_ENABLE_DEPTH_INFINITE |
                  (f->depth_inv ? FFX_FRAMEINTERPOLATION_ENABLE_DEPTH_INVERTED : 0);
        d.maxRenderSize = {f->w, f->h};
        d.displaySize = {f->ow, f->oh};
        d.backBufferFormat = ffxGetSurfaceFormatVK(f->color_format);
        d.previousInterpolationSourceFormat = ffxGetSurfaceFormatVK(f->color_format);
        d.backendInterface = backend;
        e = ffxFrameInterpolationContextCreate(&ctx, &d);
        if (e != FFX_OK) {
            log_fsr3_fg("[fsr3-fg] context creation failed: %d", (int)e);
            return false;
        }
        have = true;
        if (!create_shared_resources()) {
            vk_fsr3_fg_destroy(dev);
            cur_w = f->w, cur_h = f->h, cur_ow = f->ow, cur_oh = f->oh;
            failed = true;
            return false;
        }
        failed = false;
        frame_id = 1;
    }

    FfxFrameInterpolationPrepareDescription prepare = {};
    prepare.commandList = ffxGetCommandListVK(cmd);
    prepare.renderSize = {f->w, f->h};
    prepare.jitterOffset = {f->jx, f->jy};
    prepare.motionVectorScale = {1, 1};
    prepare.frameTimeDelta = f->dt_ms;
    prepare.cameraNear = f->near_z;
    prepare.cameraFar = f->far_z > f->near_z ? f->far_z : FLT_MAX;
    prepare.viewSpaceToMetersFactor = 1;
    prepare.cameraFovAngleVertical = f->fov_y;
    prepare.depth = resource(f->depth, f->depth_format, f->w, f->h,
                             VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT,
                             L"FSR3_FG_InputDepth", FFX_RESOURCE_STATE_COMPUTE_READ);
    prepare.motionVectors = resource(f->mv, VK_FORMAT_R16G16_SFLOAT, f->w, f->h,
                                     VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT,
                                     L"FSR3_FG_InputMotionVectors", FFX_RESOURCE_STATE_COMPUTE_READ);
    bool output_ready = frame_id > 1 && !f->reset;
    prepare.frameID = frame_id++;
    prepare.dilatedDepth = shared_dilated_depth;
    prepare.dilatedMotionVectors = shared_dilated_motion_vectors;
    prepare.reconstructedPrevDepth = shared_reconstructed_prev_depth;
    memcpy(prepare.cameraPosition, f->camera_position, sizeof prepare.cameraPosition);
    memcpy(prepare.cameraUp, f->camera_up, sizeof prepare.cameraUp);
    memcpy(prepare.cameraRight, f->camera_right, sizeof prepare.cameraRight);
    memcpy(prepare.cameraForward, f->camera_forward, sizeof prepare.cameraForward);

    FfxErrorCode e = ffxFrameInterpolationPrepare(&ctx, &prepare);
    if (e != FFX_OK) {
        log_fsr3_fg("[fsr3-fg] prepare failed: %d", (int)e);
        return false;
    }

    FfxFrameInterpolationDispatchDescription dispatch = {};
    dispatch.commandList = ffxGetCommandListVK(cmd);
    dispatch.displaySize = {f->ow, f->oh};
    dispatch.renderSize = {f->w, f->h};
    dispatch.currentBackBuffer = resource(f->color, f->color_format, f->ow, f->oh,
                                          VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT,
                                          L"FSR3_FG_CurrentBackBuffer", FFX_RESOURCE_STATE_COMPUTE_READ);
    dispatch.currentBackBuffer_HUDLess = resource(f->hudless, f->color_format, f->ow, f->oh,
                                                   VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT,
                                                   L"FSR3_FG_HUDLessBackBuffer", FFX_RESOURCE_STATE_COMPUTE_READ);
    dispatch.output = resource(f->out, f->out_format, f->ow, f->oh,
                               VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT,
                               L"FSR3_FG_Output", FFX_RESOURCE_STATE_UNORDERED_ACCESS);
    dispatch.interpolationRect.left = 0;
    dispatch.interpolationRect.top = 0;
    dispatch.interpolationRect.width = (int32_t)f->ow;
    dispatch.interpolationRect.height = (int32_t)f->oh;
    dispatch.opticalFlowScale = {0, 0};
    dispatch.opticalFlowBlockSize = 8;
    dispatch.cameraNear = f->near_z;
    dispatch.cameraFar = f->far_z > f->near_z ? f->far_z : FLT_MAX;
    dispatch.viewSpaceToMetersFactor = 1;
    dispatch.cameraFovAngleVertical = f->fov_y;
    dispatch.frameTimeDelta = f->dt_ms;
    dispatch.reset = f->reset;
    dispatch.backBufferTransferFunction = FFX_BACKBUFFER_TRANSFER_FUNCTION_SRGB;
    dispatch.minMaxLuminance[0] = 0;
    dispatch.minMaxLuminance[1] = 1;
    dispatch.frameID = prepare.frameID;
    dispatch.dilatedDepth = shared_dilated_depth;
    dispatch.dilatedMotionVectors = shared_dilated_motion_vectors;
    dispatch.reconstructedPrevDepth = shared_reconstructed_prev_depth;

    e = ffxFrameInterpolationDispatch(&ctx, &dispatch);
    if (e != FFX_OK) {
        log_fsr3_fg("[fsr3-fg] dispatch failed: %d", (int)e);
        failed = true;
        return false;
    }
    successful_dispatches++;
    if (output_ready) ready_outputs++;
    if (successful_dispatches == 1 || successful_dispatches % 120 == 0)
        log_fsr3_fg("[fsr3-fg] successful dispatches: %llu; outputs ready: %llu",
                    (unsigned long long)successful_dispatches, (unsigned long long)ready_outputs);
    return output_ready;
}
