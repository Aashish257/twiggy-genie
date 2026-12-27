/** Genie: a lamp whose smoke grows into the twig of the logo. */
export default function GenieMark() {
  return (
    <svg className="genie-mark" viewBox="0 0 64 64" aria-hidden="true">
      <rect className="genie-tile" width="64" height="64" rx="18" />
      <path className="genie-twig" d="M31 33c-5-5 5-8 1-14-1-2-1-5 1-8" />
      <path
        className="genie-leaf"
        d="M33 12c1-5 5-7 10-6 0 5-4 8-10 6zM32 19c-3-5-8-6-12-3 2 5 7 6 12 3zM32.5 24c3-4 8-5 12-1-3 4-8 5-12 1z"
      />
      <path className="genie-handle" d="M43 39c5-5 11-3 10 2-1 4-6 6-12 6" />
      <path
        className="genie-lamp"
        d="M24 36c0-2 3-3 7-3s7 1 7 3c4 0 6 1 6 3 0 7-5 11-10 12v2c3 0 5 1 5 3H23c0-2 2-3 5-3v-2c-7-1-9-7-19-13 6-2 11 0 15-2z"
      />
    </svg>
  )
}
