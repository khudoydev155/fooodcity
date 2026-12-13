export function flyToCart(source: HTMLElement): void {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  const targets = [...document.querySelectorAll<HTMLElement>('[data-cart-target]')].filter(
    (element) => {
      const rect = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden';
    },
  );
  const target = targets.find((element) => element.closest('.mobile-cart-bar')) ?? targets[0];
  if (!target) return;

  const from = source.getBoundingClientRect();
  const to = target.getBoundingClientRect();
  const startX = from.left + from.width / 2;
  const startY = from.top + from.height / 2;
  const flyer = document.createElement('span');
  flyer.className = 'cart-fly-dot';
  flyer.textContent = '+';
  flyer.setAttribute('aria-hidden', 'true');
  flyer.style.left = `${startX - 12}px`;
  flyer.style.top = `${startY - 12}px`;
  flyer.style.setProperty('--fly-x', `${to.left + to.width / 2 - startX}px`);
  flyer.style.setProperty('--fly-y', `${to.top + to.height / 2 - startY}px`);
  flyer.addEventListener('animationend', () => flyer.remove(), { once: true });
  document.body.append(flyer);
}
