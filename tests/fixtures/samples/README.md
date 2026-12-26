# Real sample files

Used by `tests/test_real_samples.py`.

## From metadata-extractor-images

Downloaded unchanged from [drewnoakes/metadata-extractor-images](https://github.com/drewnoakes/metadata-extractor-images),
whose README says: "You are free to use these media files however you wish."

| File | Folder there | Camera or source |
|---|---|---|
| Apple iPhone 4.jpg | jpg | iPhone 4 |
| Samsung GT-I9000 (Galaxy S).jpg | jpg | Samsung Galaxy S |
| Canon EOS 7D.jpg | jpg | Canon EOS 7D |
| Nikon D5000.jpg | jpg | Nikon D5000 |
| Sony DSC-HX5V (2).jpg | jpg | Sony DSC-HX5V |
| Olympus PEN E-P3.jpg | jpg | Olympus PEN E-P3 |
| IMG_2927.HEIC | heic | iPhone |
| Nikon Coolpix P7000.webp | webp | Nikon Coolpix P7000 |
| HTC Desire.webp | webp | HTC Desire |
| sampleWithExifData.png | png | software; date in a PNG text chunk |
| apple-livephoto-quicktime.mov | mov | iPhone 14 Pro Live Photo |
| with-gps.mov | mov | iPhone 6 |
| with-gps.mp4 | mp4 | phone |
| Nokia 6.1.mp4 | mp4 | Nokia 6.1 |
| Sony ILCE-7M3 (A7M3).mp4 | mp4 | Sony A7 III |
| sample.3gp | 3gp | 3GP sample |
| Issue 649.avif | avif | converted photo |
| balloon.jp2 | jp2 | software; date in XMP |
| Kodak DC50.kdc | kdc | Kodak DC50 |
| sample_3GPP2.3g2 | 3g2 | 3GPP2 sample |
| sample_iPod.m4v | m4v | iPod video sample |
| Sony ILCE-7M3 (A7M3).mts | mts | Sony A7 III |
| MVI_4823.AVI | avi | Canon camera |
| 100_0306.AVI | avi | Kodak camera |

### Cut to save space

The start of larger files from the same collection. The dates are at the start of
the file, so they read the same as in the whole file. These do not open as pictures or
play in full.

| File | Folder there | Kept |
|---|---|---|
| Sony ILCE-7M3 (A7M3).arw | arw | first 128 KB |
| Canon EOS 70D.cr2 | cr2 | first 128 KB |
| Canon EOS R3.cr3 | cr3 | first 128 KB |
| Kodak DCS Pro SLRn.dcr | dcr | first 128 KB |
| Ricoh GR.dng | dng | first 128 KB |
| Nikon D70.nef | nef | first 128 KB |
| Olympus E-M10.orf | orf | first 128 KB |
| Pentax K-x.pef | pef | first 128 KB |
| Fujifilm X-E1.raf | raf | first 128 KB |
| Panasonic DMC-GF7.rw2 | rw2 | first 128 KB |
| Leica D-LUX (Typ 109).rwl | rwl | first 128 KB |
| Samsung NX500.srw | srw | first 128 KB |
| Sigma DP1 Quattro.x3f | x3f | first 128 KB |
| Sony ILCE-7M4 (A7M4).HIF | heif | first 128 KB |
| Sony ILCE-7M4 (A7M4).heif | heif | first 128 KB |
| 20190706142908.m2ts | m2ts | first 1 MB |

The expected dates in the tests come from that collection's metadata files
(written by metadata-extractor) and from ffprobe, not from this app.

## Demo files

No openly licensed WhatsApp or Telegram files could be found, so these were made
from the samples above, named as the apps name them, with all metadata removed
(both apps strip it):

| File | Made from |
|---|---|
| IMG-20240615-WA0003.jpg | Samsung GT-I9000 (Galaxy S).jpg, re-saved by Pillow at 800 px, no EXIF |
| photo_2023-11-05_21-14-07.jpg | Canon EOS 7D.jpg, re-saved by Pillow at 800 px, no EXIF |
| VID-20230102-WA0011.mp4 | with-gps.mp4, `ffmpeg -c copy -map_metadata -1` |
| video_2022-08-19_10-30-45.mp4 | with-gps.mp4, `ffmpeg -c copy -map_metadata -1` |
