# Photos and recordings

Meal photos and voice notes need a private Google Cloud Storage bucket, so they only work online. Without one, you can still record, listen and download on the spot, and log everything in words.

## Switch it on

1. Create a bucket with uniform access, and with public access prevention enforced. The app checks both, and refuses a bucket without them.
2. Let the API's service account read the bucket's settings, and read, create and replace the files in it. Replacing needs the permission to delete objects.
3. Set `MEDIA_BUCKET` on the API. The website needs nothing, and the browser never talks to the bucket itself.

## Limits

- Recordings: five minutes and 10 MB, as WebM, MP4, Ogg or WAV. They are kept as they are.
- Photos: 8 MB and 20 megapixels, as JPEG, PNG or WebP. They are saved as JPEG of at most 2048 pixels a side, without their hidden details such as place and time.
- In total 1 GB and 1,000 files, and 200 new ones a day. A note or a meal can hold ten.

## How it behaves

- A draft lives only in the browser until you send it. If sending fails, it stays there so you can try again or download it. Leaving the page loses it, and the app asks first where the browser lets it.
- A half-finished upload shows as pending, and counts until you retry or delete it.
- Deleting a note or a meal keeps its files. Delete those in the library.
- Deleting a file removes it from the app at once. Your bucket may keep older versions or backups, depending on its settings.
- File names, contents and links never reach the logs, and no file ever has a public address.

Voice messages to Coach are something else: they are turned into text and not kept. See [VOICE.md](VOICE.md).
