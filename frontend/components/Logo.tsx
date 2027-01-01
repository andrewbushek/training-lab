/** A lab flask that is also a road, its center line in the app's red. app/icon.svg and public/icons hold the same drawing. */
export function Logo() {
  return <svg viewBox="0 0 32 32" fill="currentColor" aria-hidden="true">
    <path d="M11.7 2.2h8.6a2.1 2.1 0 0 1 0 4.2H20v5.7l8.1 12.3c1.6 2.5-.1 5.4-3 5.4H6.9c-2.9 0-4.6-2.9-3-5.4L12 12.1V6.4h-.3a2.1 2.1 0 0 1 0-4.2z" />
    <path fill="var(--logo-line)" d="M15.3 8.7h1.4l.3 3.5h-2zM14.8 15h2.4l.5 4.6h-3.4zM14 22.6h4l.8 7.2h-5.6z" />
  </svg>;
}
