/* Extraído de templates/base.html (01/12/2026) para o navegador guardar em cache.
 * Carregado no mesmo ponto da página, sem defer: a ordem de execução é a mesma de antes.
 * Não use tags do Django aqui (este arquivo não passa pelo template). */
    (function () {
        // ---- Efeito de "pressionar" em botões e âncoras estilizadas como botão ----
        var BTN_SELECTOR = 'button, input[type="submit"], input[type="button"], input[type="reset"], [role="button"], .btn';

        function isButtonLike(el) {
            if (!el || el.nodeType !== 1) return false;
            if (el.matches(BTN_SELECTOR)) return true;
            // Âncoras/labels que usam o padrão Tailwind de botão do projeto
            // (cor de fundo sólida + cantos arredondados). Ignora bg só de hover.
            if (el.matches('a, label, summary')) {
                var c = typeof el.className === 'string' ? el.className : '';
                return /(^|\s)bg-(primary|secondary|orange|blue|green|red|yellow|purple|indigo|pink|gray|teal|cyan|emerald)-\d/.test(c)
                    && /(^|\s)rounded/.test(c);
            }
            return false;
        }

        function releaseAll() {
            var pressed = document.querySelectorAll('.rc-pressed');
            for (var i = 0; i < pressed.length; i++) pressed[i].classList.remove('rc-pressed');
        }

        document.addEventListener('pointerdown', function (e) {
            if (e.button && e.button !== 0) return; // só clique principal
            var el = e.target.closest(BTN_SELECTOR + ', a, label, summary');
            if (el && isButtonLike(el) && !el.disabled && el.getAttribute('aria-disabled') !== 'true') {
                el.classList.add('rc-pressed');
            }
        }, true);

        ['pointerup', 'pointercancel', 'pointerleave', 'dragstart', 'contextmenu'].forEach(function (ev) {
            document.addEventListener(ev, releaseAll, true);
        });
        window.addEventListener('blur', releaseAll);
        document.addEventListener('scroll', releaseAll, { capture: true, passive: true });

        // ---- Skeleton de imagens: remove o shimmer e revela a imagem ao carregar ----
        function clearSkeleton(img) {
            img.classList.add('rc-loaded');
            var holder = img.closest('.rc-skeleton');
            if (holder) holder.classList.remove('rc-skeleton');
        }

        function initImgSkeletons(root) {
            var imgs = (root || document).querySelectorAll('img.rc-img-fade');
            for (var i = 0; i < imgs.length; i++) {
                (function (img) {
                    if (img.dataset.rcImgInit === '1') return;
                    img.dataset.rcImgInit = '1';
                    if (img.complete && img.naturalWidth > 0) {
                        clearSkeleton(img);
                    } else {
                        img.addEventListener('load', function () { clearSkeleton(img); }, { once: true });
                        img.addEventListener('error', function () { clearSkeleton(img); }, { once: true });
                    }
                })(imgs[i]);
            }
        }

        window.rcInitImgSkeletons = initImgSkeletons;
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', function () { initImgSkeletons(); });
        } else {
            initImgSkeletons();
        }
    })();
    
