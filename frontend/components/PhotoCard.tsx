"use client";

import type { ReactNode } from "react";
import { usePhoto } from "@/lib/photos";
import type { AreaPhoto } from "@/lib/types";

/** Decorative: the words beside it say what matters, so it has no alt text. Fills its container. */
function Picture({ src, focus }: { src: string; focus?: string | null }) {
  // eslint-disable-next-line @next/next/no-img-element
  return <img className="place-photo" src={src} style={focus ? { objectPosition: focus } : undefined} alt="" decoding="async" />;
}

/** A small square of the place, or whatever stands in for it. */
export function PhotoThumb({ photo, fallback }: { photo: AreaPhoto | null | undefined; fallback: ReactNode }) {
  const src = usePhoto(photo, true);
  return src ? <Picture src={src} focus={photo?.focus} /> : src === null ? fallback : null;
}

/** The essentials over a photo of the place: a chip, a title and one figure. Without a photo it is a plain white card. */
export function PhotoCard({ photo, chip, figure, caption, children }: { photo: AreaPhoto | null | undefined; chip: ReactNode; figure?: ReactNode; caption?: string; children: ReactNode }) {
  const src = usePhoto(photo);
  return <div className="photo-card" data-photo={src === null ? undefined : ""}>
    {src ? <Picture src={src} focus={photo?.focus} /> : null}
    <span className="photo-chip">{chip}</span>
    <div className="photo-foot">
      <div className="photo-text">{children}{src !== null && caption ? <p className="photo-caption">{caption}</p> : null}</div>
      {figure}
    </div>
  </div>;
}

/** Title, author and license, on the page that shows the photo. */
export function PhotoCredit({ photo }: { photo: AreaPhoto }) {
  if (photo.own) return <>{photo.subject}, your own photo.</>;
  return <><a href={photo.source} target="_blank" rel="noreferrer">{photo.title}</a> by {photo.author}, <a href={photo.licenseUrl} target="_blank" rel="noreferrer">{photo.license}</a>. Cropped and resized.</>;
}

/** Every photo on the page once, folded at its end. */
export function PhotoCredits({ photos }: { photos: (AreaPhoto | null | undefined)[] }) {
  const shown = [...new Map(photos.flatMap((photo) => (photo ? [[photo.id, photo] as const] : []))).values()];
  return shown.length ? <details className="photo-credits">
    <summary>Photo credits</summary>
    <ul>{shown.map((photo) => <li key={photo.id}><PhotoCredit photo={photo} /></li>)}</ul>
  </details> : null;
}
