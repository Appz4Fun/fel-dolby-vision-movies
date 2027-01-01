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
  const scan = f => f?.analysis?.input_kind === "mkv" ? null : f?.analysis?.dovi_tool;
  function status(f) {
    const result = scan(f)?.classification ?? f?.additional_characteristics?.dv_classification;
    return labels.has(result) ? result : "Unverified";
  }
  function chip(label) {
    const [key, text] = labels.get(label);
    return `<b class="dv-chip dv-${key}" title="${text}">${label}</b>`;
  }
  const badge = f => chip(status(f));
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
    const raw = key => f?.analysis?.input_kind !== "mkv" && f?.analysis?.[key]?.available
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
  return {badge, legend, video, audio, detail, status};
})();
