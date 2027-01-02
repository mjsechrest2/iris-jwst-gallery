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



class TestJWSTL2Pipeline(unittest.TestCase):
    def test_assign_nircam_rgb_bands_broad_medium_narrow(self):
        try:
            import jwst_l2_destripe_drizzle as l2
        except ImportError as exc:
            self.skipTest(f"astropy/requests unavailable: {exc}")
        b, g, r = l2.assign_nircam_rgb_bands(["F115W", "F150W", "F277W", "F356W", "F444W"])
        self.assertIn("F115W", [k for k, _ in b])
        self.assertIn("F277W", [k for k, _ in g])
        self.assertIn("F444W", [k for k, _ in r])

        # Medium-band only (e.g. #422 Abell 370 Dragon Arc)
        b2, g2, r2 = l2.assign_nircam_rgb_bands(["F360M", "F460M", "F480M"])
        self.assertEqual([k for k, _ in b2], ["F360M"])
        self.assertEqual([k for k, _ in g2], ["F460M"])
        self.assertEqual([k for k, _ in r2], ["F480M"])

        # Narrowband mix (e.g. #079 Double Shell PN)
        b3, g3, r3 = l2.assign_nircam_rgb_bands(["F115W", "F187N", "F212N"])
        self.assertTrue(b3 and g3 and r3)

    def test_destripe_native_nircam_cal_removes_amp_and_1f_banding(self):
        try:
            import jwst_l2_destripe_drizzle as l2
        except ImportError as exc:
            self.skipTest(f"astropy/requests unavailable: {exc}")
        rng = np.random.default_rng(123)
        sci = rng.normal(0.0, 0.05, size=(512, 512)).astype(np.float32)
        # 4 amplifier pedestal offsets
        for ai, off in enumerate([0.0, 0.8, -0.5, 1.1]):
            sci[:, ai * 128 : (ai + 1) * 128] += off
        # Fast-readout row 1/f banding
        y = np.arange(512)[:, None]
        sci += (0.4 * np.sin(2 * np.pi * y / 19.0)).astype(np.float32)
        dq = np.zeros((512, 512), dtype=np.uint32)
        dq[10:15, 20:25] = l2.DQ_HOT
        clean, valid = l2.destripe_native_nircam_cal(sci, dq, n_passes=2, n_amps=4)
        self.assertFalse(bool(valid[12, 22]))
        amp_meds = [float(np.median(clean[:, ai * 128 : (ai + 1) * 128][valid[:, ai * 128 : (ai + 1) * 128]])) for ai in range(4)]
        self.assertLess(max(amp_meds) - min(amp_meds), 0.05, f"Amp seam remained: {amp_meds}")

    def test_render_museum_rgb_adaptive_knee_faint_target(self):
        try:
            import tempfile
            import jwst_l2_destripe_drizzle as l2
        except ImportError as exc:
            self.skipTest(f"astropy/requests unavailable: {exc}")
        rng = np.random.default_rng(99)
        R = rng.normal(0.0, 0.08, size=(256, 256)).astype(np.float32)
        G = rng.normal(0.0, 0.08, size=(256, 256)).astype(np.float32)
        B = rng.normal(0.0, 0.08, size=(256, 256)).astype(np.float32)
        # Add faint galaxy core (low SNR)
        yy, xx = np.ogrid[:256, :256]
        gal = 0.65 * np.exp(-((yy - 128) ** 2 + (xx - 128) ** 2) / (2 * 6.0 ** 2))
        R += gal * 1.1; G += gal; B += gal * 0.9
        with tempfile.NamedTemporaryFile(suffix=".jpg") as tf:
            u8 = l2.render_museum_rgb(R, G, B, tf.name, q=120.0, adaptive_knee=True)
            lum = 0.299 * u8[..., 0] + 0.587 * u8[..., 1] + 0.114 * u8[..., 2]
            d5 = float((lum < 5.0).mean() * 100.0)
            self.assertLess(float(np.median(lum)), 16.0, "Faint-target sky blew up")
            self.assertEqual(d5, 0.0, f"Dead-black crush detected: D5={d5:.2f}%")

    def test_drizzle_stack_rejects_cosmic_ray_outlier(self):
        try:
            from astropy.wcs import WCS
            import jwst_l2_destripe_drizzle as l2
        except ImportError as exc:
            self.skipTest(f"astropy/requests unavailable: {exc}")
        sz = 80
        w = WCS(naxis=2)
        w.wcs.crpix = [sz / 2.0, sz / 2.0]
        w.wcs.cdelt = [-0.04 / 3600.0, 0.04 / 3600.0]
        w.wcs.crval = [150.0, 2.0]
        w.wcs.ctype = ["RA---TAN", "DEC--TAN"]
        yy, xx = np.mgrid[0:sz, 0:sz]
        ra_g, dec_g = w.all_pix2world(xx, yy, 0)
        rng = np.random.default_rng(7)
        frames = []
        for i in range(4):
            sci = rng.normal(0.0, 0.05, size=(sz, sz)).astype(np.float32)
            if i == 0:
                sci[40, 40] = 50.0  # single-frame CR spike
            frames.append((sci, np.ones((sz, sz), dtype=bool), w))
        out, _ = l2.drizzle_stack_exposures(frames, ra_g, dec_g, sz, sigma_rej=3.0)
        self.assertLess(float(out[40, 40]), 1.0, f"CR spike survived drizzle: {out[40, 40]}")


class TestIrisJWSTPipelineV22(unittest.TestCase):
    def test_museum_defects_and_size_validator(self):
        from PIL import Image
        import iris_jwst_pipeline as pipe
        # Clean control passes
        rng = np.random.default_rng(42)
        arr = np.clip(8.0 + rng.normal(0, 0.6, (256, 256, 3)), 0, 255).astype(np.uint8)
        self.assertTrue(pipe.check_museum_defects(Image.fromarray(arr))["ok"])
        # Saturation hole blocked
        hole = arr.copy()
        hole[110:140, 110:140, :] = 230
        hole[120:128, 120:128, :] = 0
        self.assertFalse(pipe.check_museum_defects(Image.fromarray(hole))["ok"])
        # Dead-black crush blocked
        self.assertFalse(pipe.check_museum_defects(Image.fromarray(np.zeros((256, 256, 3), dtype=np.uint8)))["ok"])
        # Size validator accepts legacy ASCII 'x' and rejects dict
        self.assertEqual(pipe.validate_plate_size_str([{"num": 40, "size": "1254x1175"}]), [])
        self.assertEqual(len(pipe.validate_plate_size_str([{"num": 1, "size": {"w": 1, "h": 1}}])), 1)


if __name__ == "__main__":
    unittest.main()
