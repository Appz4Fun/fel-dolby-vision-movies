# FEL Dolby Vision Movies

Just click the link

https://fel-dolby-vision-movies.xbmc4lyfe.com/#cinema

In [Edition comparison](https://fel-dolby-vision-movies.xbmc4lyfe.com/#compare), the title menu lists matching releases alphabetically. Use the search bar to narrow the list.

### Reading the video and audio badges

Cinema shows the activity badge beside the audio format. Open the release
for video and audio details. Signal shows **100%** for a complete verified
scan of the named stream, remux or season. A remux can have a full scan
while the original disc has only a sample. Other retail editions need their
own evidence. An unknown percentage means coverage has yet to be established.

Open **How Dolby Vision works** above any view. Think of the extra picture
layer as a clear sheet over a drawing. It can carry small corrections.

| Badge | What the scan found |
| --- | --- |
| FEL – Active | At least 1 in 100 frames had changes on the sheet. |
| FEL – Sparse | Some frames had changes, fewer than 1 in 100. |
| FEL – Flat | The stream signals FEL but the sheet stayed blank throughout. |
| MEL | Dolby Vision instructions without extra picture detail. |
| Mixed | Both FEL and MEL occurred in the same stream. |
| Unverified | Insufficient evidence for this edition or its activity. |

These are catalog labels, not quality ratings. **FEL listed** means the catalog
has FEL evidence but a full activity scan is still missing. A different retail
package does not inherit the result. DV P7 means Dolby Vision Profile 7.
CM identifies content mapping. BL identifies the encoded base layer, including
its rate in Mb/s and depth in bits. Audio labels show the format and channel
layout when known, for example TrueHD/Atmos 7.1, DD+/Atmos 5.1 or DTS-HD MA 5.1.

### Comparing disc posting sizes

Recovery files can make two postings of the same disc look very different.
The evidence worker uses src/fleet_size.py to subtract recognized PAR2
files before comparing candidates. It keeps estimates above 96% and below
122% of the archived disc size when known, then at least 80% of the largest
remaining payload. Storage planning still uses the full posting size.
These checks cannot establish a disc match or a Dolby Vision classification.
