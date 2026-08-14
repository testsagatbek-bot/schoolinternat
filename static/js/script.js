const langButton = document.getElementById("langButton");
const langMenu = document.getElementById("langMenu");
const menuButton = document.getElementById("menuButton");
const mobileNav = document.getElementById("mobileNav");

langButton?.addEventListener("click", (event) => {
    event.stopPropagation();
    langMenu.classList.toggle("open");
});

document.addEventListener("click", () => {
    langMenu?.classList.remove("open");
});

menuButton?.addEventListener("click", () => {
    mobileNav.classList.toggle("open");
    menuButton.classList.toggle("active");
});

document.querySelectorAll(".mobile-nav a").forEach((link) => {
    link.addEventListener("click", () => {
        mobileNav.classList.remove("open");
        menuButton.classList.remove("active");
    });
});

const header = document.getElementById("siteHeader");

window.addEventListener("scroll", () => {
    header?.classList.toggle("scrolled", window.scrollY > 10);
});

// Stage 6 lightbox for gallery/news photos
(function () {
    const items = Array.from(document.querySelectorAll('[data-lightbox]'));
    const box = document.getElementById('lightbox');
    if (!items.length || !box) return;
    const image = box.querySelector('img');
    const caption = box.querySelector('.lightbox-caption');
    let current = 0;
    function show(index) {
        current = (index + items.length) % items.length;
        image.src = items[current].dataset.lightbox;
        caption.textContent = items[current].dataset.caption || '';
        box.classList.add('open');
        document.body.style.overflow = 'hidden';
    }
    function close() { box.classList.remove('open'); document.body.style.overflow = ''; }
    items.forEach((item, index) => item.addEventListener('click', () => show(index)));
    box.querySelector('.lightbox-close')?.addEventListener('click', close);
    box.querySelector('.lightbox-prev')?.addEventListener('click', () => show(current - 1));
    box.querySelector('.lightbox-next')?.addEventListener('click', () => show(current + 1));
    box.addEventListener('click', (e) => { if (e.target === box) close(); });
    document.addEventListener('keydown', (e) => {
        if (!box.classList.contains('open')) return;
        if (e.key === 'Escape') close();
        if (e.key === 'ArrowLeft') show(current - 1);
        if (e.key === 'ArrowRight') show(current + 1);
    });
})();

const accessibilityToggle = document.getElementById('accessibilityToggle');
if (accessibilityToggle) {
  accessibilityToggle.addEventListener('click', () => {
    document.body.classList.toggle('accessibility-mode');
    accessibilityToggle.setAttribute('aria-pressed', document.body.classList.contains('accessibility-mode') ? 'true' : 'false');
  });
}
