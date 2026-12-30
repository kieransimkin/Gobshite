// Native PCM selection: half-open frame ranges, never resample or edit the source.
const MAX_WAV = 8 * 1024 ** 2;
const ascii = (view, offset, word) => [...word].every((c, i) => view.getUint8(offset + i) === c.charCodeAt(0));

export function validRange(start, end, frames) {
  return [start, end, frames].every(Number.isSafeInteger) && start >= 0 && start < end && end <= frames;
}

export function parseRange(start, end, frames) {
  if (typeof start !== "string" || typeof end !== "string" || !start || !end || /[^0-9]/.test(start) || /[^0-9]/.test(end)) return null;
  const a = Number(start), b = Number(end);
  return validRange(a, b, frames) ? { start: a, end: b } : null;
}

export function frameAt(fraction, frames) {
  if (!Number.isFinite(fraction) || !Number.isSafeInteger(frames) || frames < 1) throw Error("Invalid waveform position");
  return Math.round(Math.max(0, Math.min(1, fraction)) * frames);
}

export function dragRange(anchor, cursor, frames) {
  if (![anchor, cursor, frames].every(Number.isSafeInteger) || frames < 1 ||
      anchor < 0 || cursor < 0 || anchor > frames || cursor > frames) throw Error("Invalid selection");
  const start = Math.min(anchor, cursor), end = Math.max(anchor, cursor);
  return start === end ? { start: Math.min(start, frames - 1), end: Math.min(start + 1, frames) } : { start, end };
}

// Gobshite's wave.writeframes emits canonical 44-byte PCM16 WAV files.
// Fail closed on unexpected layout, format, length or mismatched detail.
export function nativeWave(bytes, rate, channels, frames) {
  if (!(bytes instanceof ArrayBuffer) || bytes.byteLength < 44 || bytes.byteLength > MAX_WAV ||
      !Number.isSafeInteger(rate) || rate < 1 || rate > 0xffffffff ||
      !Number.isSafeInteger(channels) || channels < 1 || channels > 0x7fff ||
      !Number.isSafeInteger(frames) || frames < 1) throw Error("Invalid native WAV");
  const v = new DataView(bytes), align = channels * 2;
  if (!ascii(v, 0, "RIFF") || !ascii(v, 8, "WAVEfmt ") || !ascii(v, 36, "data") ||
      v.getUint32(4, true) !== bytes.byteLength - 8 || v.getUint32(16, true) !== 16 ||
      v.getUint16(20, true) !== 1 || v.getUint16(22, true) !== channels ||
      v.getUint32(24, true) !== rate || v.getUint32(28, true) !== rate * align ||
      v.getUint16(32, true) !== align || v.getUint16(34, true) !== 16 ||
      v.getUint32(40, true) !== frames * align || bytes.byteLength !== 44 + frames * align)
    throw Error("Native WAV differs from candidate");
  return align;
}

export function sliceNativeWave(bytes, rate, channels, frames, start, end) {
  const align = nativeWave(bytes, rate, channels, frames);
  if (!validRange(start, end, frames)) throw Error("Invalid native frame selection");
  const length = (end - start) * align;
  const result = new Uint8Array(44 + length);
  result.set(new Uint8Array(bytes, 0, 44));
  result.set(new Uint8Array(bytes, 44 + start * align, length), 44);
  const v = new DataView(result.buffer);
  v.setUint32(4, result.byteLength - 8, true);
  v.setUint32(40, length, true);
  return result.buffer;
}
