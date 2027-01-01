// Shared by Cinema and Classic. Never infer activity from the bitrate.
const AV = (() => {
  const labels = new Map([
    ["FEL – Active", ["active", "The extra picture layer carries changes regularly."]],
    ["FEL – Sparse", ["sparse", "The extra layer changes fewer than 1 in 100 frames."]],
    ["FEL – Flat", ["flat", "The disc says FEL, but the extra picture layer stays blank."]],
    ["MEL", ["mel", "The player gets instructions without extra picture detail."]],
    ["Mixed", ["mixed", "The video switches between FEL and MEL."]],
    ["Unverified", ["unknown", "We need more evidence to tell how this edition uses its layer."]],
  ]);
  const escape = s => String(s).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
  // Pre-classifier remux packets require an independent catalog record
  // binding the full decode and RPU digest to the exact scanned file.
  function scan(f) {
    const dv = f?.analysis?.dovi_tool;
    if (!dv || (dv.status && dv.status !== "ok") || dv.complete_stream === false) return null;
    if (f.analysis.input_kind !== "mkv") return dv;
    if (dv.status !== "ok") return null;
    if (dv.complete_stream === true) return dv;
    const record = f.additional_characteristics?.bitstream_verification;
    const check = dv.residual_check;
    const n = record?.remux_frames;
    const changed = check?.non_neutral_frames;
    if (dv.classification != null || !Number.isSafeInteger(n) || n <= 0 ||
        !/^[a-f0-9]{64}$/.test(dv.rpu_sha256) || dv.rpu_sha256 !== record.remux_rpu_sha256 ||
        dv.total_rpus !== n || dv.fel_frames !== n || dv.mel_frames !== 0 ||
        dv.residuals_enabled_frames !== n || check?.decoded_frames !== n ||
        check.ffmpeg_errors !== "" || !Number.isSafeInteger(changed) || changed < 0 ||
        changed > n || check.neutral_frames !== n - changed ||
        record.remux_non_neutral_frames !== changed) return null;
    return {...dv, complete_stream:true, classification: changed === 0 ? "FEL – Flat" :
      changed * 100 < n ? "FEL – Sparse" : "FEL – Active"};
  }
  const remux = f => f?.analysis?.input_kind === "mkv" && !!scan(f);
  // Legacy season reports document full coverage in the signed catalog.
  // Require the actual disc and clip counts to agree with that record.
  function seasonScanned(f) {
    const record = f?.additional_characteristics?.bitstream_verification;
    if (typeof record !== "string" || f.fel_evidence?.evidence_type !== "disc-bitstream" ||
        status(f) !== "FEL – Flat") return false;
    const counts = record.match(/all (\d+) episode streams across (\d+) discs.*all ([\d,]+) RPUs/);
    const discs = f.tv_discs;
    if (!counts || !discs?.length || discs.length !== Number(counts[2]) ||
        !discs.every(d => d.key && d.streams?.length) ||
        new Set(discs.map(d => d.key)).size !== discs.length) return false;
    const clips = discs.flatMap(d => d.streams);
    return clips.length === Number(counts[1]) &&
      clips.every(c => Number.isSafeInteger(c.fel_frames) && c.fel_frames > 0 &&
        c.non_neutral_frames === 0 && c.mel_frames === 0) &&
      clips.reduce((sum,c) => sum + c.fel_frames,0) === Number(counts[3].replaceAll(",",""));
  }
  function signal(f) {
    const dv = scan(f);
    const complete = dv?.status === "ok" && dv.complete_stream === true &&
      Number.isSafeInteger(dv.total_rpus) && dv.total_rpus > 0 &&
      labels.has(dv.classification) && dv.classification !== "Unverified";
    const season = !f?.analysis && seasonScanned(f);
    if (!complete && !season) return '<small>Scan coverage unknown</small>';
    const scope = season ? "season" : remux(f) ? "remux" : "stream";
    const sampled = scope === "remux" && f.additional_characteristics?.bitstream_verification?.disc_sample_frames;
    const note = Number.isSafeInteger(sampled) && sampled > 0 ? ` · disc sample only (${sampled} frames)` : "";
    return `<small>100% · ${scope} scanned${note}</small><span class="meter"><i style="width:100%"></i></span>`;
  }
  function status(f) {
    const result = scan(f)?.classification ?? f?.additional_characteristics?.dv_classification;
    return labels.has(result) ? result : "Unverified";
  }
  function chip(label) {
    const [key, text] = labels.get(label);
    return `<b class="dv-chip dv-${key}" title="${text}">${label}</b>`;
  }
  const badge = f => chip(status(f)) + (remux(f) ? " · remux" : "");
  const legend = `<details class="dv-guide"><summary>How Dolby Vision works · ${[...labels.keys()].map(chip).join(" ")}</summary>
    <p>Think of a movie as a drawing with a clear sheet on top. The sheet can add little corrections. The labels describe that sheet, not picture quality.</p>
    <div>${[...labels].map(([k,[,v]]) => `<div>${chip(k)} ${v}</div>`).join("")}</div>
    <p>Active means at least 1 in 100 frames changed. A catalog FEL listing can still have unverified activity. CM is the content mapping version. BL means the base picture. Bit depth and bitrate describe the encoded video track.</p></details>`;
  const sound = s => s.replace(/Dolby Digital Plus/gi,"DD+").replace(/Dolby Digital/gi,"DD")
    .replace(/Dolby TrueHD/gi,"TrueHD").replace(/DTS\s*:\s*X/gi,"DTS:X")
    .replace(/DTS[ -]HD:?\s*(Master Audio|MA)/gi,"DTS-HD MA")
    .replace(/(DD\+|TrueHD)\s*[/ ]\s*(Dolby )?Atmos/gi,"$1/Atmos");
  const audio = f => escape([...new Set((f?.audio_formats || []).map(sound))].join(" · ") || "—");
  function video(f) {
    const dv = scan(f);
    // Import preserves ffprobe's text output. Keep each stream separate so
    // audio or enhancement-layer fields cannot leak into the base track.
    const raw = key => (f?.analysis?.input_kind !== "mkv" || remux(f)) && f?.analysis?.[key]?.available
      ? f.analysis[key].raw : "";
    const report = raw("bdinfo") || f?.evidence?.report || f?.tv_discs?.map(d => d.report).join("\n") || "";
    const track = [...raw("ffprobe").matchAll(/\[STREAM\]([\s\S]*?)\[\/STREAM\]/g)]
      .map(m => Object.fromEntries(m[1].trim().split(/\r?\n/).map(line => line.split("="))))
      .find(s => s.codec_type === "video" && Number(s.height) >= 2160);
    const lines = report.match(/^.*HEVC Video.*2160p.*$/gim) || [];
    const rates = lines.map(l => Number(l.match(/([\d,]+)\s*kbps/i)?.[1]?.replaceAll(",","")) / 1000).filter(Boolean);
    if (!rates.length && Number(track?.bit_rate) > 0) rates.push(Number(track.bit_rate)/1e6);
    const rate = rates.length ? [...new Set([Math.min(...rates),Math.max(...rates)].map(x => x.toFixed(2)))].join("–") : "";
    const depth = lines[0]?.match(/\b(10|12)\s*bits?\b/i)?.[1] || track?.pix_fmt?.match(/p(10|12)/)?.[1];
    const cm = (dv?.rpu_summary_raw || "").match(/CM v?(2\.9|4\.0)/i)?.[1] || f?.additional_characteristics?.dv_cm;
    const known = status(f) !== "Unverified";
    const fields = [known || f?.fel_confirmed ? "DV P7" : "", !known && f?.fel_confirmed ? "FEL listed" : "",
      cm && "CM " + cm, rate && rate + " Mb/s" + (lines.length ? " BL" : ""), depth && depth + "bit BL"];
    return `<span class="dv-video">${badge(f)} ${escape(fields.filter(Boolean).join(" · "))}</span>`;
  }
  const detail = f => `<div class="dv-detail"><strong>Video</strong><div>${video(f)}</div><strong>Audio</strong><div>${audio(f)}</div></div>`;
  const compact = f => `<span class="dv-mini">${video(f)}<em>Audio · ${audio(f)}</em></span>`;
  return {badge, legend, video, audio, detail, status, compact, signal};
})();
