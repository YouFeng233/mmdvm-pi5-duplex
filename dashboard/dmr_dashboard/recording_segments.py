# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded PTT segmentation for an explicitly authorized passive recording sink."""
from collections import OrderedDict
from dataclasses import dataclass
from .recording_audio import Decoder, split_burst
from .recording_dmr import clear_emb, clear_lc, parse
from .recording_config import valid_channel_target,channel_authorized

@dataclass
class _Call:
    packet:object
    seen:float
    started:float
    decoder:object=None
    handle:object=None
    sequence:object=None
    packets:int=0
    missing:int=0
    corrected:int=0
    erased:int=0
    samples:int=0

class Segments:
    """Single consumer, at most four decoders; sink I/O never in radio thread.

    Entries explicitly select slot, target ID and RF/NET; target '*' permits
    all group calls only. Empty authorization still records nothing. A
    monotonic clock; start timestamps for metadata are resolved by the sink.
    """
    def __init__(self, sink, authorized=(), decoder_factory=Decoder):
        self.sink=sink
        self.authorized=frozenset(authorized)
        for entry in self.authorized:
            if (len(entry)!=4 or type(entry[0]) is not int or entry[0] not in (1,2)
                or not valid_channel_target(entry[1],entry[2])
                or type(entry[2]) is not bool or entry[3] not in ('RF','NET')):
                raise ValueError('Invalid authorized recording channel')
        self.decoder_factory=decoder_factory
        self.calls={}
        self.closed=OrderedDict()
        self.dropped=0

    def _identity(self,p,direction):
        return (p.slot,direction,p.stream,p.source,p.target,p.private)

    def _forget(self,identity,now):
        self.closed[identity]=now+120
        self.closed.move_to_end(identity)
        while len(self.closed)>128:self.closed.popitem(last=False)

    def _finish(self,key,reason,now,abort=False):
        call=self.calls.pop(key,None)
        if call is None:return
        self._forget(self._identity(call.packet,key[1]),now)
        try:
            if call.handle is not None:
                if abort:self.sink.abort(call.handle,reason)
                else:self.sink.finish(call.handle,{
                    'ended_reason':reason,'audio_seconds':call.samples/8000,
                    'packets':call.packets,'missing_packets':call.missing,
                    'corrected_bits':call.corrected,'erased_frames':call.erased})
        finally:
            if call.decoder is not None:call.decoder.close()

    def expire(self,now):
        for identity,until in list(self.closed.items()):
            if until<now:self.closed.pop(identity,None)
        for key,call in list(self.calls.items()):
            if now-call.seen>=1.5:self._finish(key,'timeout',now)
            elif now-call.started>=300:self._finish(key,'maximum_duration',now)

    def accept(self,data,direction,now):
        if direction not in ('RF','NET'):raise ValueError('Unknown recording direction')
        self.expire(now)
        try:p=parse(data)
        except ValueError:
            self.dropped+=1
            return
        identity=self._identity(p,direction);key=(p.slot,direction)
        if identity in self.closed:return
        authorization=(p.slot,p.target,p.private,direction)
        if not channel_authorized(self.authorized,authorization):return
        call=self.calls.get(key)
        same=call is not None and self._identity(call.packet,direction)==identity
        if p.kind=='header':
            try:
                lc=clear_lc(p.burst)
                if lc!={'source':p.source,'target':p.target,'private':p.private}:
                    raise ValueError('LC and packet identity differ')
            except ValueError:
                if same:self._finish(key,'unproven_signaling',now,abort=True)
                self._forget(identity,now)
                return
            if same:
                call.seen=now
                return
            if call is not None:self._finish(key,'superseded',now)
            self.calls[key]=_Call(p,now,now)
            return
        if not same:return # Missing/late-entry header is never assumed clear.
        if p.kind=='privacy':
            self._finish(key,'privacy',now,abort=True)
            return
        if p.kind=='end':
            try:
                if clear_lc(p.burst,terminator=True)!={'source':p.source,'target':p.target,'private':p.private}:
                    raise ValueError('Terminator identity differs')
            except ValueError:
                self._finish(key,'unproven_terminator',now,abort=True)
                return
            self._finish(key,'ptt_release',now)
            return
        if p.kind!='voice':return
        if p.voice_index and not clear_emb(p.burst):
            self._finish(key,'privacy_or_damaged_emb',now,abort=True)
            return
        gap=0
        if call.sequence is not None:
            advance=(p.sequence-call.sequence)&255
            if advance==0 or advance>127:return # Duplicate or out-of-order.
            gap=advance-1
            if gap>20:
                self._finish(key,'packet_gap',now)
                return
        try:
            if call.handle is None:
                call.decoder=self.decoder_factory()
                call.handle=self.sink.start(p,direction,now)
            if gap:
                # At most 1.2 seconds of silence per gap, never synthesize
                # guessed speech or mix a second slot/direction into this PTT.
                self.sink.write(call.handle,bytes(gap*960))
                call.samples+=gap*480
                call.missing+=gap
            for frame in split_burst(p.burst):
                pcm,stats=call.decoder.frame(frame)
                self.sink.write(call.handle,pcm)
                call.corrected+=stats['corrected_bits']
                call.erased+=int(stats['erased'])
                call.samples+=160
            call.sequence=p.sequence
            call.packets+=1
            call.seen=now
        except Exception:
            self._finish(key,'recording_failure',now,abort=True)
            raise

    def close(self,now):
        for key in list(self.calls):self._finish(key,'recorder_stopped',now)
