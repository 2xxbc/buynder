import { useState } from 'react'

// A sealed product picture. Boxes are not card-shaped, so it fits the whole picture inside a square
// (never cropped) and shows a plain placeholder when the picture is missing or broken.
export default function SealedImage({ src, alt = '', className = 'w-16' }) {
  const [brokenSrc, setBrokenSrc] = useState(null)
  const shape = `aspect-square rounded-chip shrink-0 self-start ${className}`
  if (!src || brokenSrc === src) {
    return (
      <div role="img" aria-label={alt || 'No picture'} className={`${shape} bg-stage-raised border border-stage-line flex items-center justify-center text-chalk-soft`}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" className="w-1/2 h-1/2" aria-hidden="true">
          <path d="M3 8l9-5 9 5v8l-9 5-9-5V8z" /><path d="M3 8l9 5 9-5M12 13v8" />
        </svg>
      </div>
    )
  }
  return <img src={src} alt={alt} loading="lazy" onError={() => setBrokenSrc(src)} className={`${shape} object-contain bg-chalk/[0.04]`} />
}
