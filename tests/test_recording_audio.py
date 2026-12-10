import json
import os
from pathlib import Path
import struct
import unittest
import wave
from dmr_dashboard.recording_audio import Decoder, split_burst

class BurstTest(unittest.TestCase):
    def test_every_voice_bit_and_signaling_exclusion(self):
        for n in range(264):
            burst=(1<<(263-n)).to_bytes(33,'big')
            result=int.from_bytes(b''.join(split_burst(burst)),'big')
            expected=0 if 108<=n<156 else 1<<(215-(n if n<108 else n-48))
            self.assertEqual(result,expected)
    def test_reject_malformed_burst(self):
        for value in (b'',b'0'*32,b'0'*34,'x'*33):
            with self.assertRaises(ValueError):split_burst(value)

@unittest.skipUnless(os.environ.get('DMR_AUDIO_LIBRARY'), 'requires compiled offline decoder')
class DecoderTest(unittest.TestCase):
    def test_synthetic_vectors_generate_non_silent_wav(self):
        path=Path(os.environ['DMR_AUDIO_VECTORS'])
        frames=path.read_bytes()
        self.assertEqual(len(frames),120*9)
        with Decoder(os.environ['DMR_AUDIO_LIBRARY']) as decoder:
            pcm=b''.join(decoder.frame(frames[n:n+9])[0] for n in range(0,len(frames),9))
            self.assertEqual(len(pcm),120*320)
            with self.assertRaises(ValueError):decoder.frame(b'')
        with self.assertRaises(ValueError):decoder.frame(frames[:9])
        decoder.close()
        samples=struct.unpack('<'+'h'*(len(pcm)//2),pcm)
        self.assertGreater(sum(abs(n) for n in samples)/len(samples),10)
        self.assertLess(sum(abs(n)==32767 for n in samples)/len(samples),.1)
        output=Path(os.environ.get('DMR_AUDIO_WAV','/tmp/dmr-audio-synthetic.wav'))
        with wave.open(str(output),'wb') as audio:
            audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000)
            audio.writeframes(pcm)
        with wave.open(str(output),'rb') as audio:
            self.assertEqual((audio.getnchannels(),audio.getsampwidth(),audio.getframerate(),audio.getnframes()),(1,2,8000,19200))
        print(json.dumps({'synthetic_wav':str(output),'seconds':2.4,'mean_absolute_pcm':sum(abs(n) for n in samples)/len(samples),
                          'scope':'Synthetic voiced parameters, not intelligible speech or handset acceptance'}))
