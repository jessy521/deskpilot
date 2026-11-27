import { useEffect, useRef } from 'react';
import styles from './Cursor.module.css';

const FOLLOW = 0.3; // share of the remaining distance covered per 60 fps frame

export function Cursor() {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || !matchMedia('(hover: hover) and (pointer: fine)').matches) return;
    let x = -100, y = -100, tx = -100, ty = -100;
    let last = performance.now();
    let first = true;
    let raf = 0;

    const move = (e: PointerEvent) => {
      tx = e.clientX;
      ty = e.clientY;
      if (first) {
        x = tx;
        y = ty;
        first = false;
      }
      el.dataset.visible = '';
    };
    const out = (e: MouseEvent) => {
      if (!e.relatedTarget) delete el.dataset.visible;
    };
    const tick = (now: number) => {
      const k = 1 - Math.pow(1 - FOLLOW, (now - last) / 16.67);
      last = now;
      x += (tx - x) * k;
      y += (ty - y) * k;
      el.style.transform = `translate3d(${x}px, ${y}px, 0) translate(-50%, -50%)`;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    window.addEventListener('pointermove', move);
    document.addEventListener('mouseout', out);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('pointermove', move);
      document.removeEventListener('mouseout', out);
    };
  }, []);

  return <div ref={ref} className={styles.cursor} aria-hidden />;
}
