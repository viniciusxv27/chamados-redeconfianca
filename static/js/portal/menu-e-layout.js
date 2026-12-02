/* Extraído de templates/base.html (01/12/2026) para o navegador guardar em cache.
 * Carregado no mesmo ponto da página, sem defer: a ordem de execução é a mesma de antes.
 * Não use tags do Django aqui (este arquivo não passa pelo template). */
        // Mobile Menu Toggle Functionality
        document.addEventListener('DOMContentLoaded', function() {
            const sidebar = document.getElementById('sidebar');
            const mainContent = document.getElementById('mainContent');
            const mobileMenuToggle = document.getElementById('mobileMenuToggle');
            const headerMobileMenuToggle = document.getElementById('headerMobileMenuToggle');
            const mobileOverlay = document.getElementById('mobileOverlay');
            const userMenuToggle = document.getElementById('userMenuToggle');
            const userMenuDropdown = document.getElementById('userMenuDropdown');

            let isMobileOpen = false;

            // Check if we're on mobile
            function isMobile() {
                return window.innerWidth < 1024;
            }

            // Initialize sidebar state
            function initializeSidebar() {
                if (isMobile()) {
                    sidebar.classList.add('-translate-x-full');
                    sidebar.classList.remove('translate-x-0');
                    sidebar.classList.remove('sidebar-collapsed');
                    mainContent.classList.remove('lg:ml-64', 'main-content-collapsed');
                    mainContent.classList.add('ml-0');
                } else {
                    sidebar.classList.remove('-translate-x-full');
                    sidebar.classList.add('translate-x-0');
                    
                    // Check if sidebar was collapsed in desktop mode
                    const savedCollapsedState = localStorage.getItem('sidebarCollapsed');
                    if (savedCollapsedState === 'true') {
                        sidebar.classList.add('sidebar-collapsed');
                        mainContent.classList.add('main-content-collapsed');
                        mainContent.classList.remove('lg:ml-64', 'ml-0');
                    } else {
                        sidebar.classList.remove('sidebar-collapsed');
                        mainContent.classList.add('lg:ml-64');
                        mainContent.classList.remove('ml-0', 'main-content-collapsed');
                    }
                }
            }

            // Mobile menu toggle functions
            // Menu e fundo escuro andam juntos pela classe rc-menu-aberto no <html> (11/11/2026): o
            // CSS só mostra o fundo com ela, e com ela o menu está na tela. Antes eram dois estados
            // soltos e o app (WebView) ficava com o fundo cinza sem o menu — a "tela cinza".
            function openMobileMenu() {
                if (!isMobile()) return;

                isMobileOpen = true;
                sidebar.classList.remove('rc-menu-saindo');
                document.documentElement.classList.add('rc-menu-aberto');
                sidebar.classList.remove('-translate-x-full');
                sidebar.classList.add('translate-x-0');
                mobileOverlay.classList.remove('hidden');
                document.body.style.overflow = 'hidden';
                animarMenu();
            }

            // Liga a animação de entrada (e a cascata dos itens) só num quadro já desenhado.
            var menuCalmo = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            function animarMenu() {
                if (menuCalmo || !window.requestAnimationFrame) return;
                requestAnimationFrame(function () {
                    var itens = sidebar.querySelectorAll('nav > ul > li > .menu-item, nav > ul > li > .menu-grupo');
                    for (var i = 0; i < itens.length; i++) { itens[i].style.setProperty('--rc-i', Math.min(i, 24)); }
                    sidebar.classList.remove('rc-menu-anima');
                    void sidebar.offsetWidth;
                    sidebar.classList.add('rc-menu-anima');
                });
            }
            sidebar.addEventListener('animationend', function (e) {
                if (e.target !== sidebar) return;
                if (e.animationName === 'rc-menu-sai') sidebar.classList.remove('rc-menu-saindo');
            });

            // Fechar vale sempre — sem olhar a largura: se o WebView informasse uma largura de
            // desktop por um instante, o fechamento era ignorado e o fundo ficava.
            function closeMobileMenu() {
                var estavaAberto = isMobileOpen && document.documentElement.classList.contains('rc-menu-aberto');
                isMobileOpen = false;
                sidebar.classList.remove('rc-menu-anima');
                // Saída animada só se estava aberto; a classe sai no fim da animação ou em 400 ms.
                if (estavaAberto && isMobile() && !menuCalmo && document.visibilityState === 'visible') {
                    sidebar.classList.add('rc-menu-saindo');
                    setTimeout(function () { sidebar.classList.remove('rc-menu-saindo'); }, 400);
                }
                document.documentElement.classList.remove('rc-menu-aberto');
                if (isMobile()) {
                    sidebar.classList.remove('translate-x-0');
                    sidebar.classList.add('-translate-x-full');
                }
                mobileOverlay.classList.add('hidden');
                document.body.style.overflow = '';
            }
            window.rcFecharMenuCelular = closeMobileMenu;

            // Página que volta do cache (botão voltar do Android) ou do segundo plano não pode
            // voltar com o menu aberto pela metade.
            window.addEventListener('pageshow', function (e) { if (e.persisted) closeMobileMenu(); });
            document.addEventListener('visibilitychange', function () {
                if (document.visibilityState === 'visible' && isMobileOpen
                    && sidebar.getBoundingClientRect().right <= 1) closeMobileMenu();
            });

            // Mobile menu button events
            if (mobileMenuToggle) {
                mobileMenuToggle.addEventListener('click', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    openMobileMenu();
                });
            }

            if (headerMobileMenuToggle) {
                // Múltiplos event listeners para garantir funcionalidade
                headerMobileMenuToggle.addEventListener('click', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    openMobileMenu();
                });
                
                // Adicionar suporte para touch em dispositivos móveis
                headerMobileMenuToggle.addEventListener('touchstart', function(e) {
                    e.preventDefault();
                    openMobileMenu();
                });
                
                // Verificar se o botão está visível
            } else {
                console.warn('Header mobile menu toggle button not found!');
            }

            // Mobile overlay click to close
            if (mobileOverlay) {
                mobileOverlay.addEventListener('click', closeMobileMenu);
            }

            // Handle window resize
            window.addEventListener('resize', function() {
                if (window.innerWidth >= 1024) {
                    // Desktop mode
                    if (isMobileOpen) {
                        closeMobileMenu();
                    }
                    initializeSidebar();
                } else {
                    // Mobile mode - reset desktop collapse state
                    sidebar.classList.remove('sidebar-collapsed');
                    mainContent.classList.remove('main-content-collapsed');
                    if (!isMobileOpen) {
                        sidebar.classList.add('-translate-x-full');
                        sidebar.classList.remove('translate-x-0');
                        mainContent.classList.remove('lg:ml-64');
                        mainContent.classList.add('ml-0');
                    }
                }
            });

            // User menu dropdown functionality
            if (userMenuToggle && userMenuDropdown) {
                const userMenuChevron = document.getElementById('userMenuChevron');
                const syncUserMenuChevron = function() {
                    if (!userMenuChevron) return;
                    const isOpen = !userMenuDropdown.classList.contains('hidden');
                    userMenuChevron.style.transform = isOpen ? 'rotate(180deg)' : 'rotate(0deg)';
                };

                userMenuToggle.addEventListener('click', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    userMenuDropdown.classList.toggle('hidden');
                    syncUserMenuChevron();
                });

                // Close dropdown when clicking outside
                document.addEventListener('click', function(e) {
                    if (!userMenuToggle.contains(e.target) && !userMenuDropdown.contains(e.target)) {
                        userMenuDropdown.classList.add('hidden');
                        syncUserMenuChevron();
                    }
                });
            }

            // Close mobile menu when clicking on sidebar links (mobile only)
            document.querySelectorAll('#sidebar a').forEach(link => {
                link.addEventListener('click', function() {
                    if (isMobile() && isMobileOpen) {
                        setTimeout(() => {
                            closeMobileMenu();
                        }, 150); // Small delay for better UX
                    }
                });
            });

            // Initialize on page load
            initializeSidebar();
            
            // Desktop Sidebar Toggle Functionality
            const desktopSidebarToggle = document.getElementById('desktopSidebarToggle');
            let isDesktopCollapsed = localStorage.getItem('sidebarCollapsed') === 'true';
            
            function toggleDesktopSidebar(forceCollapse = null) {
                if (isMobile()) return; // Only work on desktop
                
                const shouldCollapse = forceCollapse !== null ? forceCollapse : !isDesktopCollapsed;
                isDesktopCollapsed = shouldCollapse;
                
                if (shouldCollapse) {
                    // Collapse sidebar
                    sidebar.classList.add('sidebar-collapsed');
                    mainContent.classList.remove('lg:ml-64', 'ml-0');
                    mainContent.classList.add('main-content-collapsed');
                } else {
                    // Expand sidebar
                    sidebar.classList.remove('sidebar-collapsed');
                    mainContent.classList.remove('main-content-collapsed', 'ml-0');
                    mainContent.classList.add('lg:ml-64');
                    animarMenu();   // os itens entram em cascata ao expandir (PC)
                }
                
                // Save state to localStorage
                localStorage.setItem('sidebarCollapsed', shouldCollapse.toString());
            }

            // /email/ recolhe o menu sozinho sem mudar a escolha guardada: nas outras páginas
            // ele continua aberto ou fechado como a pessoa deixou.
            window.rcRecolherMenu = function () {
                if (isMobile()) return;
                // O resize reaplica a escolha guardada (initializeSidebar): vale o que está na tela.
                isDesktopCollapsed = sidebar.classList.contains('sidebar-collapsed');
                if (isDesktopCollapsed) return;
                let salvo = null;
                try { salvo = localStorage.getItem('sidebarCollapsed'); } catch (e) { /* sem storage */ }
                toggleDesktopSidebar(true);
                try {
                    if (salvo === null) localStorage.removeItem('sidebarCollapsed');
                    else localStorage.setItem('sidebarCollapsed', salvo);
                } catch (e) { /* sem storage */ }
            };

            if (desktopSidebarToggle) {
                desktopSidebarToggle.addEventListener('click', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    toggleDesktopSidebar();
                });
            }
            
            // Debug function para verificar elementos do menu
            function debugMobileMenu() {
                
                if (headerMobileMenuToggle) {
                    const styles = getComputedStyle(headerMobileMenuToggle);
                }
            }
            
            // Executar debug após um breve delay
            setTimeout(debugMobileMenu, 1000);
            
            // Adicionar debug no resize
            let resizeTimeout;
            window.addEventListener('resize', function() {
                clearTimeout(resizeTimeout);
                resizeTimeout = setTimeout(debugMobileMenu, 500);
            });
            
            // Inicializar sistema de notificações
            if (typeof initializeNotificationSystem === 'function') {
                initializeNotificationSystem();
            }
            
            // Verificar status de push notifications e mostrar prompt se necessário
            checkPushNotificationStatus();
            
            // Função para verificar status das push notifications
            function checkPushNotificationStatus() {
                const pushPrompt = document.getElementById('pushNotificationPrompt');
                const pushBtn = document.getElementById('enablePushNotificationsBtn');
                const pushTooltip = document.getElementById('pushPromptTooltip');
                
                if (!pushPrompt || !('Notification' in window)) {
                    return; // Navegador não suporta
                }
                
                // Verificar se já foi perguntado antes (evitar spam)
                if (sessionStorage.getItem('pushPromptShown') === 'true') {
                    return;
                }
                
                // Verificar permissão atual
                if (Notification.permission === 'default') {
                    // Mostrar prompt após 5 segundos
                    setTimeout(() => {
                        pushPrompt.classList.remove('hidden');
                        
                        // Mostrar tooltip ao passar o mouse
                        if (pushBtn && pushTooltip) {
                            pushBtn.addEventListener('mouseenter', () => {
                                pushTooltip.classList.remove('hidden');
                            });
                            
                            pushBtn.addEventListener('mouseleave', () => {
                                pushTooltip.classList.add('hidden');
                            });
                        }
                        
                        // Auto-esconder após 30 segundos
                        setTimeout(() => {
                            pushPrompt.classList.add('hidden');
                            sessionStorage.setItem('pushPromptShown', 'true');
                        }, 30000);
                        
                    }, 5000);
                }
                // Se permission === 'denied' ou 'granted', não mostrar nada
            }
            
            // Fechar dropdown ao clicar fora
            document.addEventListener('click', function(e) {
                const notificationBell = document.getElementById('notification-bell');
                const notificationDropdown = document.getElementById('notification-dropdown');
                
                if (notificationBell && notificationDropdown && 
                    !notificationBell.contains(e.target) && 
                    !notificationDropdown.contains(e.target)) {
                    notificationDropdown.classList.add('hidden');
                }
            });

            
            // Display notifications
            function displayNotifications(notifications) {
                if (notifications.length === 0) {
                    notificationsList.innerHTML = '<div class="p-4 text-gray-500 text-center">Nenhuma notificação</div>';
                    return;
                }
                
                const notificationsHTML = notifications.map(notification => `
                    <div class="p-3 border-b border-gray-100 hover:bg-gray-50 ${!notification.is_read ? 'bg-blue-50' : ''}" data-id="${notification.id}">
                        <div class="flex items-start space-x-3">
                            <div class="flex-shrink-0">
                                ${getNotificationIcon(notification.notification_type)}
                            </div>
                            <div class="flex-1 min-w-0">
                                <p class="text-sm font-medium text-gray-900 truncate">
                                    ${notification.title}
                                </p>
                                <p class="text-xs text-gray-500 mt-1">
                                    ${stripHtmlTags(notification.message)}
                                </p>
                                <p class="text-xs text-gray-400 mt-1">
                                    ${formatDate(notification.created_at)}
                                </p>
                            </div>
                            ${!notification.is_read ? '<div class="w-2 h-2 bg-blue-500 rounded-full flex-shrink-0"></div>' : ''}
                        </div>
                    </div>
                `).join('');
                
                notificationsList.innerHTML = notificationsHTML;
                
                // Add click handlers to open modal
                notificationsList.querySelectorAll('[data-id]').forEach(item => {
                    item.addEventListener('click', function() {
                        const notificationId = this.getAttribute('data-id');
                        const notification = notifications.find(n => n.id == notificationId);
                        if (notification) {
                            openNotificationModal(notification);
                        }
                    });
                });
            }
            
            // Update notification badge
            function updateNotificationBadge(count) {
                if (count > 0) {
                    notificationBadge.textContent = count > 99 ? '99+' : count;
                    notificationBadge.classList.remove('hidden');
                } else {
                    notificationBadge.classList.add('hidden');
                }
            }
            
            // Mark notification as read
            function markAsRead(notificationId, reloadNotifications = true) {
                fetch(`/api/notifications/${notificationId}/mark-read/`, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]').value
                    }
                })
                .then(response => response.json())
                .then(data => {
                    if (data.success && reloadNotifications) {
                        loadNotifications(); // Reload to update UI
                    }
                });
            }
            
            // Get notification icon based on type
            function getNotificationIcon(type) {
                const icons = {
                    'FILE': '<i class="fas fa-file text-blue-500"></i>',
                    'TICKET': '<i class="fas fa-ticket-alt text-yellow-500"></i>',
                    'TRAINING': '<i class="fas fa-graduation-cap text-green-500"></i>',
                    'COMMUNICATION': '<i class="fas fa-bullhorn text-orange-500"></i>',
                    'TICKET_UPDATE': '<i class="fas fa-sync text-blue-500"></i>',
                    'SYSTEM': '<i class="fas fa-cog text-gray-500"></i>'
                };
                return icons[type] || '<i class="fas fa-bell text-gray-500"></i>';
            }
            
            // Strip HTML tags from text
            function stripHtmlTags(html) {
                const temp = document.createElement('div');
                temp.innerHTML = html;
                return temp.textContent || temp.innerText || '';
            }
            
            // Format date
            function formatDate(dateString) {
                const date = new Date(dateString);
                const now = new Date();
                const diffInMinutes = Math.floor((now - date) / (1000 * 60));
                
                if (diffInMinutes < 1) return 'Agora';
                if (diffInMinutes < 60) return `${diffInMinutes}m atrás`;
                if (diffInMinutes < 1440) return `${Math.floor(diffInMinutes / 60)}h atrás`;
                return date.toLocaleDateString('pt-BR');
            }
            
            // Load notifications count on page load
            fetch('/api/notifications/count/')
                .then(response => response.json())
                .then(data => updateNotificationBadge(data.count))
                .catch(error => console.error('Error loading notification count:', error));

            // Notification Modal functionality
            const notificationModal = document.getElementById('notificationModal');
            const closeNotificationModalBtn = document.getElementById('closeNotificationModal');
            const modalMarkAsReadBtn = document.getElementById('modalMarkAsRead');
            
            let currentNotification = null;

            // Open notification modal
            function openNotificationModal(notification) {
                currentNotification = notification;
                
                // Populate modal content
                document.getElementById('modalNotificationIcon').innerHTML = getNotificationIcon(notification.notification_type);
                document.getElementById('modalNotificationTitle').textContent = notification.title;
                document.getElementById('modalNotificationMessage').innerHTML = notification.message;
                document.getElementById('modalNotificationType').textContent = getNotificationTypeLabel(notification.notification_type);
                document.getElementById('modalNotificationDate').textContent = formatFullDate(notification.created_at);
                
                // Handle related URL
                const urlContainer = document.getElementById('modalNotificationUrl');
                const linkElement = document.getElementById('modalNotificationLink');
                if (notification.related_url) {
                    linkElement.href = notification.related_url;
                    urlContainer.classList.remove('hidden');
                } else {
                    urlContainer.classList.add('hidden');
                }
                
                // Update mark as read button visibility
                const markAsReadBtn = document.getElementById('modalMarkAsRead');
                if (notification.is_read) {
                    markAsReadBtn.classList.add('hidden');
                } else {
                    markAsReadBtn.classList.remove('hidden');
                }
                
                // Show modal
                notificationModal.classList.remove('hidden');
                
                // Mark as read automatically when opened
                if (!notification.is_read) {
                    markAsRead(notification.id, false); // false = don't reload notifications immediately
                }
            }

            // Close notification modal
            function closeNotificationModal() {
                notificationModal.classList.add('hidden');
                currentNotification = null;
                // Reload notifications to update the dropdown
                if (!notificationDropdown.classList.contains('hidden')) {
                    loadNotifications();
                }
            }

            // Get notification type label
            function getNotificationTypeLabel(type) {
                const labels = {
                    'FILE': 'Novo Arquivo',
                    'TICKET': 'Novo Chamado',
                    'TRAINING': 'Novo Treinamento',
                    'COMMUNICATION': 'Novo Comunicado',
                    'TICKET_UPDATE': 'Atualização de Chamado',
                    'SYSTEM': 'Sistema'
                };
                return labels[type] || 'Notificação';
            }

            // Format full date
            function formatFullDate(dateString) {
                const date = new Date(dateString);
                return date.toLocaleString('pt-BR', {
                    day: '2-digit',
                    month: '2-digit', 
                    year: 'numeric',
                    hour: '2-digit',
                    minute: '2-digit'
                });
            }

            // Event listeners for modal
            if (closeNotificationModalBtn) {
                closeNotificationModalBtn.addEventListener('click', closeNotificationModal);
            }

            if (modalMarkAsReadBtn) {
                modalMarkAsReadBtn.addEventListener('click', function() {
                    if (currentNotification) {
                        markAsRead(currentNotification.id, true); // true = reload notifications
                        closeNotificationModal();
                    }
                });
            }

            // Close modal when clicking outside
            if (notificationModal) {
                notificationModal.addEventListener('click', function(e) {
                    if (e.target === notificationModal) {
                        closeNotificationModal();
                    }
                });
            }
        });
    
