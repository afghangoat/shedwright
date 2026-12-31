// Minimal MP4 writer for one H.264 track without B-frames, fed by the browser's own encoder.
"use strict";

function writeMp4({ width, height, fps, config, samples }) {
  const u32 = v => [(v >>> 24) & 255, (v >>> 16) & 255, (v >>> 8) & 255, v & 255], u16 = v => [(v >> 8) & 255, v & 255];
  const str = s => [...s].map(c => c.charCodeAt(0)), zero = n => new Array(n).fill(0);
  const box = (type, ...body) => { const b = body.flat(); return [...u32(b.length + 8), ...str(type), ...b]; };
  const full = (type, flags, ...body) => box(type, u32(flags), ...body);
  const scale = fps * 512, total = samples.length * 512, ms = Math.round(samples.length / fps * 1000);
  const matrix = [0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000].flatMap(u32);
  const table = (items, f) => [...u32(items.length), ...items.flatMap(f)];
  const keys = samples.map((s, i) => s.key ? i + 1 : 0).filter(Boolean);
  const ftyp = box("ftyp", str("isom"), u32(512), str("isomiso2avc1mp41"));
  const moov = offset => box("moov",
    full("mvhd", 0, u32(0), u32(0), u32(1000), u32(ms), u32(0x10000), u16(0x100), zero(10), matrix, zero(24), u32(2)),
    box("trak",
      full("tkhd", 3, u32(0), u32(0), u32(1), u32(0), u32(ms), zero(8), u16(0), u16(0), u16(0), u16(0), matrix, u32(width * 65536), u32(height * 65536)),
      box("mdia",
        full("mdhd", 0, u32(0), u32(0), u32(scale), u32(total), u16(0x55c4), u16(0)),
        full("hdlr", 0, u32(0), str("vide"), zero(12), str("video"), [0]),
        box("minf", full("vmhd", 1, zero(8)), box("dinf", full("dref", 0, u32(1), full("url ", 1))),
          box("stbl",
            full("stsd", 0, u32(1), box("avc1", zero(6), u16(1), zero(16), u16(width), u16(height), u32(0x480000), u32(0x480000), u32(0), u16(1), zero(32), u16(24), u16(0xffff),
              box("avcC", [...config]), box("colr", str("nclx"), u16(1), u16(1), u16(1), [0]))),
            full("stts", 0, u32(1), u32(samples.length), u32(512)),
            full("stss", 0, table(keys, u32)),
            full("stsc", 0, u32(1), u32(1), u32(samples.length), u32(1)),
            full("stsz", 0, u32(0), table(samples, s => u32(s.data.length))),
            full("stco", 0, u32(1), u32(offset)))))));
  const size = samples.reduce((n, s) => n + s.data.length, 0);
  const head = moov(0), offset = ftyp.length + head.length + 8;
  const out = new Uint8Array(offset + size);
  out.set([...ftyp, ...moov(offset), ...u32(size + 8), ...str("mdat")]);
  let at = offset;
  for (const s of samples) { out.set(s.data, at); at += s.data.length; }
  return out;
}

async function recordMp4({ canvas, fps, seconds, draw, bitrate = 4e6, progress }) {
  const { width, height } = canvas, samples = [];
  let config = null, failure = null;
  const encoder = new VideoEncoder({
    output(chunk, meta) {
      if (meta && meta.decoderConfig && meta.decoderConfig.description) config = new Uint8Array(meta.decoderConfig.description.slice(0));
      const data = new Uint8Array(chunk.byteLength); chunk.copyTo(data);
      samples.push({ data, key: chunk.type === "key", t: chunk.timestamp });
    },
    error(e) { failure = e; },
  });
  const settings = { codec: "avc1.640028", width, height, bitrate, framerate: fps, latencyMode: "quality", avc: { format: "avc" } };
  if (!(await VideoEncoder.isConfigSupported(settings)).supported) throw new Error("This browser cannot encode H.264 at this size.");
  encoder.configure(settings);
  const frames = Math.round(seconds * fps);
  for (let i = 0; i < frames; i++) {
    if (failure) throw failure;
    draw(i / fps);
    const frame = new VideoFrame(canvas, { timestamp: Math.round(i * 1e6 / fps), duration: Math.round(1e6 / fps) });
    encoder.encode(frame, { keyFrame: i % (fps * 2) === 0 });
    frame.close();
    while (encoder.encodeQueueSize > 3) await new Promise(r => setTimeout(r, 2));
    if (progress && i % 30 === 0) await progress(i / frames);
  }
  await encoder.flush();
  if (failure) throw failure;
  if (samples.some((s, i) => i && s.t <= samples[i - 1].t)) throw new Error("The encoder reordered frames; this writer does not support that.");
  return writeMp4({ width, height, fps, config, samples });
}
