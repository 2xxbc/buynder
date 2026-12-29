// Shrink a phone photo in the browser before it is uploaded: long side at most MAX_SIDE px, JPEG quality 0.9.
// Phone photos are often 5 to 15 MB; two of them together can pass the server's upload limit. The picture is drawn
// the right way up (the browser applies the EXIF rotation), and the re-saved JPEG carries no metadata.
// If anything goes wrong the original file is sent as it is, so shrinking can never make the check fail.

export const MAX_SIDE = 2400
export const QUALITY = 0.9

export async function shrinkPhoto(file, maxSide = MAX_SIDE) {
  try {
    if (!file || !file.type.startsWith('image/')) return file
    const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height))
    if (scale === 1 && file.size < 2 * 1024 * 1024 && file.type === 'image/jpeg') { bitmap.close?.(); return file }   // already small
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(bitmap.width * scale))
    canvas.height = Math.max(1, Math.round(bitmap.height * scale))
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    bitmap.close?.()
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', QUALITY))
    if (!blob || blob.size >= file.size) return file                  // never make it bigger
    return new File([blob], (file.name || 'photo').replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' })
  } catch {
    return file
  }
}
