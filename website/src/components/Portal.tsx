import { useEffect, useRef, type MutableRefObject } from 'react';
import styles from './Portal.module.css';
import { PhoneFace } from './PhoneFace';
import { Scene } from './Scene';
import { PHONE_W, PLANE_H, PLANE_W, cardQuad } from '../lib/card';
import { inOut, lerpQuad, quadToMatrix3d, rectQuad, scaleQuad, segment as seg } from '../lib/quad';

export type PortalState = { scale: number; face: number; flash: number; p: number };

// Motion, as fractions of the scroll progress p.
const DOLLY = 0.18; // camera move into the scene
const DOLLY_END = 0.7;
const TURN_END = 0.45;
const TURN_HEIGHT = 1.06;
const GROW = [0.5, 0.82] as const;
const COVER_OVERHANG = 1.2;
const FACE_OUT = [0.15, 0.4] as const;
const RIM_IN = [0.1, 0.4] as const;
const FILL_IN = [0.35, 0.62] as const;

type Props = {
  state: MutableRefObject<PortalState>;
  reduced: boolean;
};

export function Portal({ state, reduced }: Props) {
  const media = useRef<HTMLDivElement>(null);
  const over = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const light = useRef<HTMLDivElement>(null);
  const portal = useRef<HTMLDivElement>(null);
  const rim = useRef<HTMLDivElement>(null);
  const fill = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const m = media.current!, o = over.current!, b = box.current!;
    const lp = light.current!, pp = portal.current!, r = rim.current!, f = fill.current!;
    let layoutDirty = true;
    let last = '';
    let raf = 0;
    const ro = new ResizeObserver(() => (layoutDirty = true));
    ro.observe(m);
    ro.observe(b);

    const frame = () => {
      raf = requestAnimationFrame(frame);
      const s = state.current;
      const p = reduced ? 0 : s.p;
      const key = `${s.scale}|${s.face}|${s.flash}|${p}`;
      if (key === last && !layoutDirty) return;
      last = key;
      layoutDirty = false;

      const W = m.offsetWidth, H = m.offsetHeight;
      const bx = b.offsetLeft, by = b.offsetTop, bw = b.offsetWidth, bh = b.offsetHeight;

      // 1. The intro grows the scene as a screen-shaped box.
      m.style.transform = o.style.transform = `scale(${s.scale})`;

      // 2. The phone in the scene.
      const base = cardQuad(bx, by, bw, bh);
      const c = { x: base.reduce((a, q) => a + q.x, 0) / 4, y: base.reduce((a, q) => a + q.y, 0) / 4 };

      // 3. Camera move in.
      const d = 1 + DOLLY * inOut(seg(p, 0, DOLLY_END));
      b.style.transformOrigin = `${c.x - bx}px ${c.y - by}px`;
      b.style.transform = `scale(${d})`;
      const inScene = scaleQuad(base, c, d);

      // 4. The phone turns to face the camera.
      const h = ((inScene[3].y - inScene[0].y + inScene[2].y - inScene[1].y) / 2) * TURN_HEIGHT;
      const turned = lerpQuad(inScene, rectQuad(c.x, c.y, (h * PLANE_W) / PLANE_H, h), inOut(seg(p, 0, TURN_END)));

      // 5. It grows past the screen (the phone inside the plane must cover it).
      const coverH = Math.max(H, (W * PLANE_H) / PHONE_W) * COVER_OVERHANG;
      const cover = rectQuad(W / 2, H / 2, (coverH * PLANE_W) / PLANE_H, coverH);
      const quad = lerpQuad(turned, cover, seg(p, GROW[0], GROW[1]) ** 3);

      // 6. Both planes get the same mapping.
      lp.style.transform = pp.style.transform = quadToMatrix3d(PLANE_W, PLANE_H, quad);

      // 7. Opacity.
      lp.style.setProperty('--face', String(s.face * (1 - seg(p, FACE_OUT[0], FACE_OUT[1]))));
      r.style.opacity = String(Math.max(s.flash, seg(p, RIM_IN[0], RIM_IN[1])));
      f.style.opacity = String(seg(p, FILL_IN[0], FILL_IN[1]));
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [state, reduced]);

  return (
    <>
      <div ref={media} className={styles.media} data-layer="media">
        <Scene ref={box} id="hero" />
        <PhoneFace ref={light} />
      </div>
      <div ref={over} className={styles.over} data-layer="over">
        <div ref={portal} className={styles.plane}>
          <div ref={fill} className={styles.fill} />
          <div ref={rim} className={styles.rim} />
        </div>
      </div>
    </>
  );
}
