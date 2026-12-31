#!/usr/bin/env python3
"""Unit tests for scripts/jwst_destripe_qc.py."""
import numpy as np
import unittest
from scipy.ndimage import rotate
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
import jwst_destripe_qc as qc


class TestJWSTDestripeQC(unittest.TestCase):
    def _clean_sky(self, size=600, seed=42):
        rng = np.random.default_rng(seed)
        base = 10.0 + rng.normal(0, 0.8, size=(size, size, 3))
        # Add a few synthetic galaxies so sky masking is exercised
        yy, xx = np.ogrid[:size, :size]
        for gy, gx, amp in [(150, 150, 120), (300, 320, 180), (450, 200, 90)]:
            base += (amp * np.exp(-((yy - gy) ** 2 + (xx - gx) ** 2) / (2 * 14.0 ** 2)))[..., None]
        return np.clip(base, 0, 255).astype(np.uint8)

    def test_clean_sky_passes(self):
        img = self._clean_sky()
        passed, failures, _ = qc.audit_jpeg_striping(img)
        self.assertTrue(passed, f"Clean synthetic sky should pass, got: {failures}")

    def test_horizontal_blue_stripes_blocked(self):
        img = self._clean_sky().astype(np.float64)
        y = np.arange(img.shape[0])[:, None]
        img[..., 2] += 3.5 * np.sin(2 * np.pi * y / 18.0)
        img = np.clip(img, 0, 255).astype(np.uint8)
        passed, failures, _ = qc.audit_jpeg_striping(img)
        self.assertFalse(passed, "Horizontal blue striping must be blocked")
        self.assertTrue(any("bg_row" in f or "fft_b_horiz" in f for f in failures), f"Unexpected failures: {failures}")

    def test_vertical_lum_stripes_blocked(self):
        img = self._clean_sky().astype(np.float64)
        x = np.arange(img.shape[1])[None, :]
        img += (3.0 * np.sin(2 * np.pi * x / 14.0))[..., None]
        img = np.clip(img, 0, 255).astype(np.uint8)
        passed, failures, _ = qc.audit_jpeg_striping(img)
        self.assertFalse(passed, "Vertical luminance striping must be blocked")
        self.assertTrue(any("col_hp_rms" in f or "fft_lum_vert" in f for f in failures), f"Unexpected failures: {failures}")

    def test_diagonal_stripes_blocked(self):
        img = self._clean_sky().astype(np.float64)
        yy, xx = np.mgrid[:img.shape[0], :img.shape[1]]
        diag = 3.2 * np.sin(2 * np.pi * (xx + yy) / 22.0)
        img += diag[..., None]
        img = np.clip(img, 0, 255).astype(np.uint8)
        passed, failures, _ = qc.audit_jpeg_striping(img)
        self.assertFalse(passed, "Diagonal striping must be blocked")
        self.assertTrue(any("max_angle_hp_rms" in f for f in failures), f"Unexpected failures: {failures}")

    def test_destriper_removes_1f_banding(self):
        rng = np.random.default_rng(7)
        arr = rng.normal(0.0, 0.2, size=(512, 512)).astype(np.float32)
        y = np.arange(512)[:, None]
        x = np.arange(512)[None, :]
        arr += (1.8 * np.sin(2 * np.pi * y / 23.0)).astype(np.float32)
        arr += (1.2 * np.cos(2 * np.pi * x / 17.0)).astype(np.float32)
        raw_rms = float(np.std([np.median(arr[i]) for i in range(512)]))
        cleaned = qc.destripe_multi_angle(arr, n_passes=2, block_len=256)
        clean_rms = float(np.std([np.median(cleaned[i]) for i in range(512)]))
        self.assertLess(clean_rms, 0.15 * raw_rms, f"Destriper failed: raw={raw_rms:.3f}, clean={clean_rms:.3f}")


if __name__ == "__main__":
    unittest.main()
