/* Extraído de templates/base.html (01/12/2026) para o navegador guardar em cache.
 * Carregado no mesmo ponto da página, sem defer: a ordem de execução é a mesma de antes.
 * Não use tags do Django aqui (este arquivo não passa pelo template). */
        const SUBMENU_ANIMATION_MS = 280;

        function syncParentSubmenuHeights(startNode) {
            let parent = startNode ? startNode.parentElement : null;
            while (parent) {
                if (parent.classList && parent.classList.contains('submenu-content') && !parent.classList.contains('hidden')) {
                    // Só recalcula pais que ainda estão no modo animado (max-height numérico).
                    if (parent.style.maxHeight && parent.style.maxHeight !== 'none') {
                        parent.style.maxHeight = parent.scrollHeight + 'px';
                    }
                }
                parent = parent.parentElement;
            }
        }

        function openSubmenu(menu, icon, menuId) {
            menu.classList.remove('hidden');
            menu.style.overflow = 'hidden';
            menu.style.transition = `max-height ${SUBMENU_ANIMATION_MS}ms ease, opacity 0.2s ease`;
            menu.style.maxHeight = '0px';
            menu.style.opacity = '0';

            requestAnimationFrame(() => {
                menu.style.opacity = '1';
                menu.style.maxHeight = menu.scrollHeight + 'px';
                syncParentSubmenuHeights(menu);
            });

            setTimeout(() => {
                if (!menu.classList.contains('hidden')) {
                    // Libera altura para evitar corte em submenus filhos abertos depois.
                    menu.style.maxHeight = 'none';
                    menu.style.overflow = 'visible';
                    syncParentSubmenuHeights(menu);
                }
            }, SUBMENU_ANIMATION_MS + 20);

            menu.style.opacity = '1';
            if (icon) icon.style.transform = 'rotate(180deg)';
            localStorage.setItem('submenu_' + menuId, 'open');
        }

        function closeSubmenu(menu, icon, menuId) {
            // Se estava livre (max-height: none), fixa a altura atual antes de animar o fechamento.
            if (!menu.style.maxHeight || menu.style.maxHeight === 'none') {
                menu.style.maxHeight = menu.scrollHeight + 'px';
            }

            menu.style.overflow = 'hidden';
            menu.style.transition = `max-height ${SUBMENU_ANIMATION_MS}ms ease, opacity 0.2s ease`;

            requestAnimationFrame(() => {
                menu.style.maxHeight = '0px';
                menu.style.opacity = '0';
                syncParentSubmenuHeights(menu);
            });

            if (icon) icon.style.transform = 'rotate(0deg)';

            setTimeout(() => {
                menu.classList.add('hidden');
                syncParentSubmenuHeights(menu);
            }, SUBMENU_ANIMATION_MS);

            localStorage.setItem('submenu_' + menuId, 'closed');
        }

        function toggleSubmenu(menuId) {
            const menu = document.getElementById(menuId);
            const icon = document.getElementById(menuId + '-icon');
            if (!menu) return;
            
            if (menu.classList.contains('hidden')) {
                openSubmenu(menu, icon, menuId);
            } else {
                closeSubmenu(menu, icon, menuId);
            }
        }
        
        // Marca no menu a página em que a pessoa está e abre o grupo dela.
        // Vale para todo item sem precisar de nada na view: cada link carrega
        // a própria rota em data-rota, e ganha o item de rota mais específica.
        document.addEventListener('DOMContentLoaded', function () {
            var aqui = window.location.pathname;
            var melhor = null, tamanhoMelhor = 0;
            document.querySelectorAll('#sidebar .menu-item[data-rota]').forEach(function (a) {
                if (a.closest('#rc-favoritos')) return;
                [a.dataset.rota].concat((a.dataset.rotasAntigas || '').split(' ')).forEach(function (rota) {
                    if (!rota || rota === '/') return;
                    if (aqui.indexOf(rota) === 0 && rota.length > tamanhoMelhor) {
                        melhor = a;
                        tamanhoMelhor = rota.length;
                    }
                });
            });
            if (!melhor && aqui === '/') {
                melhor = document.querySelector('#sidebar .menu-item[data-rota="/"]');
            }
            if (!melhor) return;

            melhor.classList.add('ativo');
            document.querySelectorAll('#rc-favoritos .menu-item').forEach(function (a) {
                if (a.dataset.rota === melhor.dataset.rota) a.classList.add('ativo');
            });

            // Abre o grupo que contém o item ativo, sem depender do que a
            // pessoa deixou aberto da última vez.
            var submenu = melhor.closest('.submenu-content');
            if (submenu) {
                var cabecalho = submenu.previousElementSibling;
                var seta = cabecalho && cabecalho.querySelector('.submenu-toggle');
                submenu.classList.remove('hidden');
                submenu.style.maxHeight = 'none';
                submenu.style.overflow = 'visible';
                submenu.style.opacity = '1';
                if (seta) seta.style.transform = 'rotate(180deg)';
                if (cabecalho) {
                    var disparo = cabecalho.querySelector('.menu-grupo');
                    if (disparo) disparo.classList.add('ativo');
                }
                try { localStorage.setItem('submenu_' + submenu.id, 'open'); } catch (e) {}
            }
        });

        // Restaurar estado dos menus ao carregar a página
        document.addEventListener('DOMContentLoaded', function() {
            const menus = [
                'vendas-menu',        // Vendas (logo abaixo da Home, 21/12/2026)
                'colaborador-menu',   // Gestão Comercial
                'gestao-menu',        // Gestão Operacional
                'financeiro-menu',    // Gestão Corporativa
                'tickets-menu',       // Chamados
                'management-menu'     // Administrativo
            ];
            
            menus.forEach(menuId => {
                const menu = document.getElementById(menuId);
                const icon = document.getElementById(menuId + '-icon');
                const state = localStorage.getItem('submenu_' + menuId);
                
                if (menu && icon) {
                    menu.style.overflow = 'hidden';
                    menu.style.transition = `max-height ${SUBMENU_ANIMATION_MS}ms ease, opacity 0.2s ease`;
                    if (state === 'open') {
                        menu.classList.remove('hidden');
                        menu.style.opacity = '1';
                        // Estado restaurado já deve ficar livre para não cortar filhos.
                        menu.style.maxHeight = 'none';
                        menu.style.overflow = 'visible';
                        icon.style.transform = 'rotate(180deg)';
                    } else {
                        menu.classList.add('hidden');
                        menu.style.maxHeight = '0px';
                        menu.style.opacity = '0';
                        icon.style.transform = 'rotate(0deg)';
                    }
                }
            });

            // Garante altura correta de todos os pais quando há submenus aninhados abertos.
            menus.forEach(menuId => {
                const menu = document.getElementById(menuId);
                if (menu && !menu.classList.contains('hidden')) {
                    syncParentSubmenuHeights(menu);
                }
            });
        });
    
