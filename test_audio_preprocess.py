"""Synthetic numeric signal tests; no speech, music, or real recordings."""
import unittest
import numpy as np

class AudioTests(unittest.TestCase):
    def test_quiet_noise_not_amplified_and_silence_stays_silent(self):
        from audio_preprocess import process_block, SR
        x=np.random.default_rng(7).normal(0,0.0001,(2*SR,2)).astype('float32')
        y=process_block(x,x)
        self.assertEqual(x.shape,y.shape)
        self.assertLessEqual(np.sqrt(np.mean(y*y)),1.02*np.sqrt(np.mean(x*x)))
        zero=np.zeros((SR,2),dtype='float32')
        self.assertTrue(np.all(process_block(zero,zero)==0))
    def test_common_level_reduces_large_dynamic_difference(self):
        from audio_preprocess import process_block, SR
        rng=np.random.default_rng(11)
        x=np.concatenate([rng.normal(0,.012,(3*SR,2)),rng.normal(0,.10,(3*SR,2))]).astype('float32')
        y=process_block(x,x)
        def ratio(a):return 20*np.log10(np.std(a[4*SR:5*SR])/np.std(a[SR:2*SR]))
        self.assertLess(abs(ratio(y)),abs(ratio(x))-6)
        self.assertTrue(np.isfinite(y).all())
