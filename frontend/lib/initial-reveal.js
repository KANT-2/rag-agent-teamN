import { useEffect, useState } from 'react';

/** Keep real children mounted for layout; reveal after their initial requests settle. */
export function useInitialReveal(identity, ready) {
  const [revealed, setRevealed] = useState(null);
  const visible = revealed === identity;
  useEffect(() => {
    if (!ready || visible) return;
    let second;
    const first=requestAnimationFrame(() => {
      second=requestAnimationFrame(() => setRevealed(identity));
    });
    return () => { cancelAnimationFrame(first); if(second != null)cancelAnimationFrame(second); };
  }, [identity,ready,visible]);
  return visible;
}
