/* Extraído de templates/base.html (01/12/2026) para o navegador guardar em cache.
 * Carregado no mesmo ponto da página, sem defer: a ordem de execução é a mesma de antes.
 * Não use tags do Django aqui (este arquivo não passa pelo template). */
    // ====================================================================
    // FUNÇÕES GLOBAIS CRÍTICAS - DEFINIDAS PRIMEIRO
    // ====================================================================
    window.switchTab = function(tab) {
        const newChatTab = document.getElementById('newChatTab');
        const myChatTab = document.getElementById('myChatTab');
        const transferChatTab = document.getElementById('transferChatTab');
        const newChatForm = document.getElementById('newChatForm');
        const myChatsList = document.getElementById('myChatsList');
        const transferRequestsView = document.getElementById('transferRequestsView');
        const activeChatView = document.getElementById('activeChatView');
        
        if (!newChatTab || !myChatTab || !transferChatTab || !newChatForm || !myChatsList || !transferRequestsView || !activeChatView) {
            console.error('switchTab: elementos não encontrados');
            return;
        }

        const accessReqTab = document.getElementById('accessReqTab');
        const accessReqView = document.getElementById('accessReqView');
        [newChatTab, myChatTab, transferChatTab, accessReqTab].filter(Boolean).forEach(button => {
            button.classList.remove('text-blue-600', 'border-blue-600', 'bg-white');
            button.classList.add('text-gray-600');
        });
        if (accessReqView) accessReqView.classList.add('hidden');

        newChatForm.classList.add('hidden');
        myChatsList.classList.add('hidden');
        transferRequestsView.classList.add('hidden');
        activeChatView.classList.add('hidden');
        
        if (tab === 'acessos' && accessReqTab && accessReqView) {
            accessReqTab.classList.add('text-blue-600', 'border-blue-600', 'bg-white');
            accessReqTab.classList.remove('text-gray-600');
            accessReqView.classList.remove('hidden');
            if (window.carregarPedidoAcesso) window.carregarPedidoAcesso();
        } else if (tab === 'new') {
            newChatTab.classList.add('text-blue-600', 'border-blue-600', 'bg-white');
            newChatTab.classList.remove('text-gray-600');
            newChatForm.classList.remove('hidden');
            if (window.loadSectors) window.loadSectors();
        } else if (tab === 'transfer') {
            transferChatTab.classList.add('text-blue-600', 'border-blue-600', 'bg-white');
            transferChatTab.classList.remove('text-gray-600');
            transferRequestsView.classList.remove('hidden');
            if (window.loadTransferSectors) window.loadTransferSectors();
            if (window.loadTransferRequests) window.loadTransferRequests();
        } else {
            myChatTab.classList.add('text-blue-600', 'border-blue-600', 'bg-white');
            myChatTab.classList.remove('text-gray-600');
            myChatsList.classList.remove('hidden');
        }
    };
    
    window.toggleChatExpand = function() {
        const chatWindow = document.getElementById('supportChatWindow');
        const expandBtn = document.getElementById('supportChatExpand');
        if (!chatWindow) return;
        const isExpanded = chatWindow.dataset.expanded === 'true';
        if (isExpanded) {
            chatWindow.style.position = 'absolute';
            chatWindow.style.width = '320px';
            chatWindow.style.height = '500px';
            chatWindow.style.top = '';
            chatWindow.style.left = '';
            chatWindow.style.right = '0';
            chatWindow.style.bottom = '64px';
            chatWindow.style.borderRadius = '0.5rem';
            chatWindow.dataset.expanded = 'false';
            if (expandBtn) {
                expandBtn.innerHTML = '<i class="fas fa-expand"></i>';
                expandBtn.title = 'Expandir';
            }
        } else {
            chatWindow.style.position = 'fixed';
            chatWindow.style.width = '100%';
            chatWindow.style.height = '100%';
            chatWindow.style.top = '0';
            chatWindow.style.left = '0';
            chatWindow.style.right = '0';
            chatWindow.style.bottom = '0';
            chatWindow.style.borderRadius = '0';
            chatWindow.dataset.expanded = 'true';
            if (expandBtn) {
                expandBtn.innerHTML = '<i class="fas fa-compress"></i>';
                expandBtn.title = 'Reduzir';
            }
        }
    };
    
