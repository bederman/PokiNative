import platform
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    platform.machine().lower() in ("arm64", "aarch64") and shutil.which("clang"),
    "requires an ARM64 host and Clang",
)
class SimdArm64Tests(unittest.TestCase):
    def test_guest_directed_rounding_uses_host_fenv(self):
        source = r"""
#include "simd.h"
#include <math.h>

int main(void) {
    Cpu cpu = {0};
    volatile float one = 1.0f, half_ulp = 0x1p-24f;
    cpu.fpcr = 1ull << 22;
    volatile float upward = op_s(&cpu, FOP_ADD, one, half_ulp, 0.0f);
    if (upward != nextafterf(one, INFINITY)) return 1;

    cpu.fpcr = 2ull << 22;
    volatile float downward = op_s(&cpu, FOP_ADD, one, half_ulp, 0.0f);
    if (downward != one) return 2;

    cpu.fpcr = 3ull << 22;
    volatile float toward_zero = op_s(&cpu, FOP_ADD, -one, -half_ulp, 0.0f);
    if (toward_zero != -one) return 3;
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory) / "simd_rounding.c"
            exe = Path(directory) / "simd_rounding"
            src.write_text(source, encoding="utf-8")
            subprocess.run(
                [
                    shutil.which("clang"),
                    "-std=gnu11",
                    "-O1",
                    f"-I{ROOT / 'runtime'}",
                    str(src),
                    "-lm",
                    "-o",
                    str(exe),
                ],
                check=True,
                cwd=ROOT,
            )
            subprocess.run([str(exe)], check=True, cwd=ROOT)


if __name__ == "__main__":
    unittest.main()
