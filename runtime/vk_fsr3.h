// AMD FSR 3.1.4 for the Vulkan backend's temporal resolve.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <vulkan/vulkan.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    VkImage color, depth, mv, out;
    VkFormat color_format, depth_format, out_format;
    uint32_t w, h, ow, oh;
    float jx, jy, dt_ms, near_z, fov_y, sharpness;
    bool reset, depth_inv;
} VkFsr3Frame;

bool vk_fsr3_record(VkPhysicalDevice phys, VkDevice dev, VkCommandBuffer cmd, const VkFsr3Frame *f);
void vk_fsr3_version(char *buf, size_t cap);
void vk_fsr3_jitter(uint32_t index, uint32_t render_w, uint32_t out_w, float *jx, float *jy);
void vk_fsr3_destroy(VkDevice dev);

#ifdef __cplusplus
}
#endif
