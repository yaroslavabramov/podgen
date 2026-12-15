import { useEffect, useRef } from 'react';
/** Prevent a completed request from navigating a user who already left its form. */
export function useMounted() {
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  return mounted;
}
