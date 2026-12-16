import { useRef, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react';

function isNoSwipeTarget(target: EventTarget | null, region: HTMLElement) {
  const control = target instanceof Element
    ? target.closest('button, input, textarea, select, a, summary, [data-no-swipe="true"]')
    : null;
  return Boolean(control && region.contains(control));
}

export function useHorizontalSwipe(onMove: (direction: -1 | 1) => void) {
  const pointerStartRef = useRef<{ x: number; y: number; pointerId: number } | null>(null);
  const swipingRef = useRef(false);
  const ignoreSwipeRef = useRef(false);
  const swipeEndRef = useRef<{ x: number; y: number; time: number } | null>(null);

  const handlePointerDown = (event: ReactPointerEvent<HTMLElement>) => {
    if (event.pointerType === 'mouse' && event.button !== 0) {
      return;
    }
    pointerStartRef.current = { x: event.clientX, y: event.clientY, pointerId: event.pointerId };
    swipingRef.current = false;
    ignoreSwipeRef.current = isNoSwipeTarget(event.target, event.currentTarget);
  };

  const handlePointerMove = (event: ReactPointerEvent<HTMLElement>) => {
    const start = pointerStartRef.current;
    if (!start || start.pointerId !== event.pointerId || ignoreSwipeRef.current) {
      return;
    }
    const deltaX = event.clientX - start.x;
    const deltaY = event.clientY - start.y;
    if (!swipingRef.current && Math.abs(deltaX) > 18 && Math.abs(deltaX) > Math.abs(deltaY) + 8) {
      swipingRef.current = true;
      event.currentTarget.setPointerCapture(event.pointerId);
    }
    if (swipingRef.current && event.pointerType === 'mouse') {
      event.preventDefault();
    }
  };

  const handlePointerEnd = (event: ReactPointerEvent<HTMLElement>) => {
    const start = pointerStartRef.current;
    if (!start || start.pointerId !== event.pointerId) {
      return;
    }
    const deltaX = event.clientX - start.x;
    const deltaY = event.clientY - start.y;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    if (swipingRef.current) {
      swipeEndRef.current = { x: event.clientX, y: event.clientY, time: performance.now() };
    }
    if (event.type !== 'pointercancel' && !ignoreSwipeRef.current && Math.abs(deltaX) > 58 && Math.abs(deltaX) > Math.abs(deltaY) + 10) {
      onMove(deltaX < 0 ? 1 : -1);
    }
    pointerStartRef.current = null;
    swipingRef.current = false;
    ignoreSwipeRef.current = false;
  };

  return {
    onPointerDown: handlePointerDown,
    onPointerMove: handlePointerMove,
    onPointerUp: handlePointerEnd,
    onPointerCancel: handlePointerEnd,
    onClickCapture: (event: ReactMouseEvent<HTMLElement>) => {
      const end = swipeEndRef.current;
      if (end && event.detail !== 0 && performance.now() - end.time < 220
        && Math.hypot(event.clientX - end.x, event.clientY - end.y) < 24) {
        event.preventDefault();
        event.stopPropagation();
      }
    },
  };
}

export function KineticCarousel<T>({
  items,
  activeIndex,
  onMove,
  renderItem,
  getKey,
  label,
}: {
  items: T[];
  label?: string;
  activeIndex: number;
  onMove: (direction: -1 | 1) => void;
  renderItem: (item: T, index: number, active: boolean) => ReactNode;
  getKey: (item: T) => string;
}) {
  const swipe = useHorizontalSwipe(onMove);
  const safeIndex = Math.max(0, Math.min(items.length - 1, activeIndex));

  return (
    <section className="carousel" aria-label={label} {...swipe}>
      <div
        className="carousel-track"
        style={{
          transform: `translate3d(calc(-${safeIndex} * (var(--carousel-tile-width) + var(--carousel-gap))), 0, 0)`,
        }}
      >
        {items.map((item, index) => (
          <div className="carousel-cell" key={getKey(item)} inert={index !== safeIndex} data-active={index === safeIndex ? 'true' : 'false'}>
            {renderItem(item, index, index === safeIndex)}
          </div>
        ))}
      </div>
    </section>
  );
}

export function PositionDots({ count, activeIndex }: { count: number; activeIndex: number }) {
  if (count <= 1) {
    return null;
  }
  return (
    <div className="position-dots" aria-label={`${activeIndex + 1} of ${count}`}>
      {Array.from({ length: count }, (_, index) => (
        <span key={index} className={index === activeIndex ? 'position-dot position-dot--active' : 'position-dot'} />
      ))}
    </div>
  );
}
