"""DASH for Encore TV: find where an MP4 or WebM stream keeps its header and index, and describe
YouTube's separate video and audio streams as one DASH manifest (MPD).

Browsers (shaka-player) and Android (ExoPlayer) both play the manifest. Every byte still
comes through the server's relay, so the manifest only holds server addresses.
"""
from xml.sax.saxutils import quoteattr


def mp4_ranges(head):
    """Byte ranges of an MP4 stream's header ("init": ftyp + moov) and segment index
    (the sidx box), read from its first bytes. Only box headers need to be in `head`.
    Returns {"init": (0, end), "index": (start, end)} or None if they aren't there."""
    pos, n = 0, len(head)
    moov_end = sidx = None
    while pos + 8 <= n:
        size = int.from_bytes(head[pos:pos + 4], "big")
        kind = head[pos + 4:pos + 8]
        if size == 1:
            if pos + 16 > n:
                break
            size = int.from_bytes(head[pos + 8:pos + 16], "big")
        elif size == 0:          # box runs to the end of the file: nothing after it
            break
        if size < 8:
            return None          # not an MP4 we understand
        if kind == b"moov":
            moov_end = pos + size
        elif kind == b"sidx":
            sidx = (pos, pos + size - 1)
            break
        elif kind in (b"moof", b"mdat"):
            break                # media started before an index: not a DASH on-demand file
        pos += size
    if moov_end is None or sidx is None:
        return None
    return {"init": (0, moov_end - 1), "index": sidx}


def _vint(b, i, keep_marker=False):
    """An EBML variable-length number at b[i]: (value, length) or (None, 0) if cut off."""
    if i >= len(b) or b[i] == 0:
        return None, 0
    n, mask = 1, 0x80
    while not b[i] & mask:
        n, mask = n + 1, mask >> 1
    if i + n > len(b):
        return None, 0
    v = b[i] if keep_marker else b[i] & (mask - 1)
    for k in range(1, n):
        v = (v << 8) | b[i + k]
    return v, n


EBML, SEGMENT, CUES, CLUSTER = 0x1A45DFA3, 0x18538067, 0x1C53BB6B, 0x1F43B675


def webm_ranges(head):
    """The same for a WebM stream: "init" = everything before the Cues (EBML header, Segment
    header, SeekHead, Info, Tracks), "index" = the Cues. YouTube's DASH WebM files keep the Cues
    right after Tracks, before the first Cluster (checked on real files, tests/fixtures/tv/heads).
    None if the Cues aren't in `head` or the file isn't laid out like that."""
    eid, n = _vint(head, 0, keep_marker=True)
    if eid != EBML:
        return None
    size, m = _vint(head, n)
    if size is None:
        return None
    pos = n + m + size
    eid, n = _vint(head, pos, keep_marker=True)
    if eid != SEGMENT:
        return None
    _, m = _vint(head, pos + n)
    if not m:
        return None
    pos += n + m                          # the Segment's children start here
    while pos < len(head):
        eid, n = _vint(head, pos, keep_marker=True)
        size, m = _vint(head, pos + n)
        if eid is None or size is None:
            return None
        if eid == CUES:
            end = pos + n + m + size - 1
            return {"init": (0, pos - 1), "index": (pos, end)}
        if eid == CLUSTER:
            return None                   # media before an index: not what we expect
        pos += n + m + size
    return None


def stream_ranges(head):
    """MP4 or WebM, whichever this is."""
    return mp4_ranges(head) or webm_ranges(head)


def _dur(secs):
    return f"PT{max(0.0, float(secs)):.3f}S"


def _rep(r, url):
    a = {"id": r["itag"], "bandwidth": str(int(r.get("bitrate") or 1)), "codecs": r["codecs"]}
    if r.get("width"):
        a["width"], a["height"] = str(r["width"]), str(r["height"])
    if r.get("fps"):
        a["frameRate"] = str(int(r["fps"]))
    attrs = " ".join(f"{k}={quoteattr(v)}" for k, v in a.items())
    i0, i1 = r["init"]
    x0, x1 = r["index"]
    return (f'      <Representation {attrs}>\n'
            f'        <BaseURL>{url(r["itag"])}</BaseURL>\n'
            f'        <SegmentBase indexRange="{x0}-{x1}"><Initialization range="{i0}-{i1}"/></SegmentBase>\n'
            f'      </Representation>\n')


def build_mpd(duration, video, audio, url):
    """A static (on-demand) MPD. `video`/`audio` are format dicts with init/index ranges;
    url(itag) gives each stream's address (relative to the manifest is fine)."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n',
           '<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" profiles="urn:mpeg:dash:profile:isoff-on-demand:2011" '
           f'type="static" minBufferTime="PT2S" mediaPresentationDuration="{_dur(duration)}">\n',
           f'  <Period duration="{_dur(duration)}">\n']
    if video:
        mime = video[0].get("mime") or "video/mp4"
        out.append(f'    <AdaptationSet contentType="video" mimeType={quoteattr(mime)} subsegmentAlignment="true" startWithSAP="1">\n')
        if video[0].get("hdr"):   # HDR10: BT.2020 colours, PQ (players that know these set up HDR before the first frame)
            out += [f'      <SupplementalProperty schemeIdUri="urn:mpeg:mpegB:cicp:{k}" value="{v}"/>\n'
                    for k, v in (("ColourPrimaries", 9), ("TransferCharacteristics", 16), ("MatrixCoefficients", 9))]
        out += [_rep(r, url) for r in video]
        out.append('    </AdaptationSet>\n')
    if audio:
        lang = audio[0].get("lang")
        la = f" lang={quoteattr(lang)}" if lang else ""
        mime = audio[0].get("mime") or "audio/mp4"
        out.append(f'    <AdaptationSet contentType="audio" mimeType={quoteattr(mime)}{la} subsegmentAlignment="true" startWithSAP="1">\n')
        out += [_rep(r, url) for r in audio]
        out.append('    </AdaptationSet>\n')
    out.append('  </Period>\n</MPD>\n')
    return "".join(out)
