const redditPost = "https://www.reddit.com/r/CoreElecOS/comments/1j3lgw2/list_of_dolby_vision_p7fel_films/";
const symbols = {
  reddit: '<path d="M12 9l2-6 5 1"/><circle cx="20" cy="4" r="1.6"/><path d="M5 11C1 7 0 14 4 15M19 11c4-4 5 3 1 4"/><ellipse cx="12" cy="15" rx="8.5" ry="6"/><path d="M9 17q3 3 6 0M9 13v1m6-1v1"/>',
  sheet: '<path d="M5 2h10l4 4v16H5zM14 2v5h5M8 10h8v8H8zM8 14h8m-4-4v8"/>',
  web: '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
  check: '<path stroke-width="3" d="M3 12l6 6L21 5"/>'
};
function icon(kind, label) {
  return '<span title="'+escapeHtml(label)+'" role="img" aria-label="'+escapeHtml(label)+'">'+
    '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'+symbols[kind]+'</svg></span>';
}
function signals(row) {
  const entry = (row.tmdb_id && records[row.media_type+'/'+row.tmdb_id]) || {};
  const urls = evidenceUrls(row);
  const report = entry.url === row.source_url && entry.report;
  const disc = !!(report && entry.disc && entry.disc === row.bluray_url && entry.date === row.bluray_release_date);
  const kinds = new Map();
  const source = report && new URL(entry.url).hostname.replace(/^www\./,'');
  const provider = source === 'hdencode.org' ? 'HDEncode' : source;
  if (report) kinds.set('check',entry.bitstream ? 'Profile 7 FEL verified from disc bitstream · '+entry.kbps+' kbps' : 'Found on '+provider+' with a large 1080p Dolby Vision track · '+entry.kbps+' kbps');
  if (entry.reddit) kinds.set('reddit','Found on Reddit CoreElec · '+entry.reddit);
  for (const url of urls) {
    let host;
    try { host = new URL(url).hostname.replace(/^www\./,''); } catch { continue; }
    if (report && (host === source || host === 'blu-ray.com')) continue;
    if (/^(old\.)?reddit\.com$/.test(host) && url.includes('/comments/1j3lgw2/')) kinds.set('reddit','Found on Reddit CoreElec');
    else if (host === 'docs.google.com' && url.includes('/spreadsheets/')) kinds.set('sheet','Found on a Google Sheet');
    else if (!report || !/(^|\.)reddit\.com$/.test(host)) kinds.set('web','Source · '+host);
  }
  const other = kinds.has('sheet') || kinds.has('web');
  const reddit = kinds.has('reddit');
  const score = disc ? (other ? 10 : reddit ? 9 : 6) :
    (report ? 4 : 1) + Number(reddit) + Number(other && !report);
  return {kinds, report, score, entry, disc, provider};
}
function srcControl(row) {
  const {kinds,report,entry} = signals(row);
  const cuts = (entry.editions || []).map((cut, index) =>
    ' <button type="button" class="bdinfo" data-cut="'+index+'">'+escapeHtml(cut.title)+' · BDInfo</button>').join('');
  const badges = Array.from(kinds, ([kind,label]) => icon(kind,label)).join('');
  return '<button type="button" class="src-toggle" data-evidence aria-label="Show sources">'+
    (badges || 'List')+'</button>'+(report ? ' <button type="button" class="bdinfo">BDInfo</button>' : '')+cuts;
}
function scoreControl(row) {
  const {score,disc} = signals(row);
  return '<strong title="'+(disc ? 'Disc edition matched' : 'Disc pairing unverified')+'">'+score+'</strong>/10';
}
document.querySelectorAll('[data-card]').forEach(card => {
  const row = data[Number(card.dataset.idx)];
  card.querySelector('.signals').innerHTML = srcControl(row)+' '+scoreControl(row);
});
document.getElementById('guide').innerHTML =
  icon('check','BDInfo')+' BDInfo · 1080p Dolby Vision above 2,100 kbps alongside 2160p HDR10 or disc bitstream verified as FEL &nbsp; '+
  icon('reddit','CoreElec')+' CoreElec film listing &nbsp; '+icon('sheet','Google Sheets')+' Google Sheets &nbsp; '+
  icon('web','Web')+' Other web source';
document.addEventListener('click', event => {
  const button = event.target.closest('.bdinfo');
  if (!button) return;
  const parent = button.closest('[data-idx]');
  const row = (parent.matches('tr') ? currentRows : data)[Number(parent.dataset.idx)];
  const primary = signals(row);
  const cut = primary.entry.editions?.[button.dataset.cut];
  const entry = cut || primary.entry;
  const report = cut ? cut.report : primary.report;
  const provider = cut ? new URL(cut.url).hostname : primary.provider;
  const dialog = document.querySelector('#report');
  dialog.querySelector('h2').textContent = (cut ? cut.title : row.movie_title)+' · '+entry.kbps+' kbps';
  if (entry.edition) dialog.querySelector('h2').textContent += ' · '+entry.edition;
  dialog.querySelector('a').textContent = provider+' report';
  dialog.querySelector('a').href = /^https?:\/\//i.test(entry.url) ? entry.url : '';
  const pre = dialog.querySelector('pre');
  pre.replaceChildren();
  if (cut) {
    pre.append(cut.note+'\n');
    for (const [href,label] of [[cut.disc,'Box set'],[cut.comparison,'Playlist comparison']]) {
      const anchor = document.createElement('a');
      anchor.href = new URL(href).href;
      if (anchor.protocol !== 'https:') continue;
      anchor.textContent = label;
      anchor.rel = 'noreferrer';
      anchor.target = '_blank';
      pre.append(anchor,'\n');
    }
  }
  const proof = entry.bitstream ? entry.bitstream.summary+'\n\n' : '';
  for (const line of (proof+report).split('\n')) {
    const el = document.createElement(/HEVC Video\s+\d+ kbps\s+1080p.*Dolby Vision/.test(line) ? 'mark' : 'span');
    el.textContent = line+'\n';
    pre.append(el);
  }
  dialog.showModal();
  pre.scrollTo(0,0);
});
