import unittest,tempfile,json
from pathlib import Path
from asr_profile import gpu_available,fingerprint,verify_audio_receipt
class ProfileTests(unittest.TestCase):
    def test_busy_gpu_blocks_optional_work(self):
        self.assertFalse(gpu_available('711, 99'))
        self.assertFalse(gpu_available('4000, 99'))
        self.assertTrue(gpu_available('4000, 9'))
        self.assertFalse(gpu_available('bad'))
    def test_source_and_model_fingerprint_change(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=p/'source.mp4';s.write_bytes(b'a');m=p/'model';m.write_bytes(b'model')
            first=fingerprint(s,s,[m],'cuda');s.write_bytes(b'changed')
            self.assertNotEqual(first,fingerprint(s,s,[m],'cuda'))
            m.write_bytes(b'model changed');self.assertNotEqual(first,fingerprint(s,s,[m],'cuda'))
    def test_processed_audio_must_match_source(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=p/'source.mp4';s.write_bytes(b'video');a=p/'audio.m4a';a.write_bytes(b'audio')
            receipt=dict(identity=dict(source=str(s.resolve()),size=s.stat().st_size,mtime_ns=s.stat().st_mtime_ns),file_size=a.stat().st_size,source_audio_duration=3,output_audio_duration=3)
            a.with_suffix('.json').write_text(json.dumps(receipt),encoding='utf8');verify_audio_receipt(s,a)
            receipt['identity']['size']+=1;a.with_suffix('.json').write_text(json.dumps(receipt),encoding='utf8')
            with self.assertRaises(ValueError):verify_audio_receipt(s,a)
