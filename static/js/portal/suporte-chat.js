/* Extraído de templates/base.html (01/12/2026) para o navegador guardar em cache.
 * Carregado no mesmo ponto da página, sem defer: a ordem de execução é a mesma de antes.
 * Não use tags do Django aqui (este arquivo não passa pelo template). */
        
        // Dados pré-carregados do backend
        try {
            window.userSupportSectors = window.RC_SETORES_SUPORTE || [];
        } catch(e) {
            console.error('Erro ao carregar setores:', e);
            window.userSupportSectors = [];
        }
        
        // ============ VARIÁVEIS GLOBAIS ============
        let currentChatId = null;
        let lastMessageId = 0;
        let pollingInterval = null;
        let selectedFile = null;
        window.pastedImageFile = window.pastedImageFile || null;
        
        
        // ============ FUNÇÕES DE ARQUIVO ============
        window.handleFileSelect = function(input) {
            const file = input.files[0];
            if (!file) return;
            
            // Validar tamanho (25MB)
            if (file.size > 25 * 1024 * 1024) {
                alert('Arquivo muito grande. Máximo: 25MB');
                input.value = '';
                return;
            }
            
            selectedFile = file;
            
            // Mostrar preview
            const container = document.getElementById('filePreviewContainer');
            const icon = document.getElementById('filePreviewIcon');
            const name = document.getElementById('filePreviewName');
            
            // Determinar ícone baseado no tipo
            if (file.type.startsWith('image/')) {
                icon.className = 'fas fa-image text-blue-500 mr-2';
            } else if (file.type.startsWith('video/')) {
                icon.className = 'fas fa-video text-purple-500 mr-2';
            } else if (file.type.startsWith('audio/')) {
                icon.className = 'fas fa-music text-green-500 mr-2';
            } else {
                icon.className = 'fas fa-file text-gray-500 mr-2';
            }
            
            name.textContent = file.name;
            container.classList.remove('hidden');
        };
        
        window.clearFilePreview = function() {
            selectedFile = null;
            document.getElementById('fileInput').value = '';
            document.getElementById('filePreviewContainer').classList.add('hidden');
        };
        
        window.handlePasteInChat = function(event) {
            
            const clipboardData = event.clipboardData || event.originalEvent?.clipboardData;
            if (!clipboardData) {
                return;
            }
            
            const items = clipboardData.items;
            
            for (let item of items) {
                if (item.type.indexOf('image') !== -1) {
                    event.preventDefault();
                    
                    const blob = item.getAsFile();
                    const reader = new FileReader();
                    
                    reader.onload = function(e) {
                        const preview = document.getElementById('pastedImagePreviewContainer');
                        const img = document.getElementById('pastedImagePreview');
                        
                        
                        if (preview && img) {
                            img.src = e.target.result;
                            preview.classList.remove('hidden');
                            
                            // Limpar arquivo selecionado anteriormente
                            clearFilePreview();
                            
                            // Armazenar arquivo para envio
                            window.pastedImageFile = new File([blob], `imagem-colada-${Date.now()}.png`, {
                                type: blob.type
                            });
                            
                            showToastNotification('Imagem colada! Clique em Enviar para anexar.', 'info');
                        } else {
                            console.error('Elementos de preview não encontrados');
                        }
                    };
                    
                    reader.readAsDataURL(blob);
                    break;
                }
            }
        };
        
        window.clearPastedImage = function() {
            const preview = document.getElementById('pastedImagePreviewContainer');
            if (preview) {
                preview.classList.add('hidden');
            }
            window.pastedImageFile = null;
        };
        
        window.showToastNotification = function(message, type = 'info') {
            const toast = document.createElement('div');
            toast.className = `fixed top-4 right-4 z-50 px-4 py-2 rounded-lg shadow-lg text-white ${
                type === 'success' ? 'bg-green-500' : 
                type === 'error' ? 'bg-red-500' : 
                'bg-blue-500'
            }`;
            toast.textContent = message;
            document.body.appendChild(toast);
            
            setTimeout(() => {
                toast.style.opacity = '0';
                toast.style.transition = 'opacity 0.5s';
                setTimeout(() => toast.remove(), 500);
            }, 3000);
        };
        
        // ============ FUNÇÕES DE POLLING TEMPO REAL ============
        function startPolling(chatId) {
            stopPolling();
            
            // Primeira chamada imediata
            pollChatUpdates(chatId);
            
            pollingInterval = setInterval(() => {
                pollChatUpdates(chatId);
            }, 3000); // A cada 3 segundos
            
        }
        
        function stopPolling() {
            if (pollingInterval) {
                clearInterval(pollingInterval);
                pollingInterval = null;
            }
        }
        
        function pollChatUpdates(chatId) {
            if (!chatId || !currentChatId) {
                return;
            }
            
            fetch(`/projects/support/chat/${chatId}/poll/?last_message_id=${lastMessageId}`)
                .then(response => {
                    if (!response.ok) {
                        throw new Error(`HTTP ${response.status}`);
                    }
                    return response.json();
                })
                .then(data => {
                    if (data.success) {
                        // Adicionar novas mensagens
                        if (data.messages && data.messages.length > 0) {
                            const messagesContainer = document.getElementById('activeChatMessages');
                            if (messagesContainer) {
                                data.messages.forEach(msg => {
                                    if (msg.id > lastMessageId) {
                                        appendMessage(messagesContainer, msg);
                                        lastMessageId = msg.id;
                                    }
                                });
                                messagesContainer.scrollTop = messagesContainer.scrollHeight;
                            }
                        }
                        
                        // Atualizar status
                        const statusEl = document.getElementById('activeChatStatus');
                        if (statusEl) {
                            statusEl.textContent = `Status: ${data.chat_status_display}${data.assigned_to ? ' | Atendente: ' + data.assigned_to : ''}`;
                        }
                        
                        // Atualizar posição na fila
                        const queueDiv = document.getElementById('queuePositionDiv');
                        const queueText = document.getElementById('queuePositionText');
                        
                        if (queueDiv && queueText) {
                            if (data.queue_position && data.chat_status !== 'EM_ANDAMENTO' && data.chat_status !== 'RESOLVIDO' && data.chat_status !== 'FECHADO') {
                                queueText.textContent = `Posição na fila: ${data.queue_position}º`;
                                queueDiv.classList.remove('hidden');
                            } else {
                                queueDiv.classList.add('hidden');
                            }
                        }
                        
                        // Atualizar protocolo se disponível
                        const protocolEl = document.getElementById('activeChatProtocol');
                        if (protocolEl && data.protocol) {
                            protocolEl.textContent = `Protocolo: ${data.protocol}`;
                        }
                    }
                })
                .catch(error => {
                    console.error('[Polling] Erro:', error);
                    // NÃO parar o polling, apenas log do erro
                });
        }
        
        function appendMessage(container, msg) {
            const messageDiv = document.createElement('div');
            messageDiv.className = `flex ${msg.is_own ? 'justify-end' : 'justify-start'}`;
            
            let filesHtml = '';
            if (msg.files && msg.files.length > 0) {
                filesHtml = msg.files.map(file => {
                    if (file.type === 'IMAGE') {
                        return `<a href="${file.url}" target="_blank" class="block mt-2"><img src="${file.url}" class="max-w-full rounded" style="max-height: 200px;"></a>`;
                    } else if (file.type === 'VIDEO') {
                        return `<video src="${file.url}" controls class="max-w-full rounded mt-2" style="max-height: 200px;"></video>`;
                    } else {
                        return `<a href="${file.url}" target="_blank" class="flex items-center mt-2 text-blue-600 hover:underline"><i class="fas fa-file mr-1"></i>${file.name}</a>`;
                    }
                }).join('');
            }
            
            messageDiv.innerHTML = `
                <div class="max-w-xs px-3 py-2 rounded-lg text-sm ${msg.is_own ? 'bg-blue-500 text-white' : 'bg-gray-200 text-gray-900'}">
                    ${!msg.is_own ? `<div class="text-xs font-medium mb-1">${msg.user.name}</div>` : ''}
                    <div>${msg.message}</div>
                    ${filesHtml}
                    <div class="text-xs ${msg.is_own ? 'text-blue-100' : 'text-gray-500'} mt-1">${msg.created_at}</div>
                    ${msg.is_internal ? '<div class="text-xs text-red-400 mt-1">Mensagem interna</div>' : ''}
                </div>
            `;
            container.appendChild(messageDiv);
        }
        
        // Suporte disponível 24h: sem restrição de horário de atendimento.
        window.isSupportChatOpen = function() {
            return true;
        };
        
        window.showOutsideHoursMessage = function() {
            const message = "Olá, seja bem vindo ao CANAL DE SUPORTE A LOJAS. Nosso horário de atendimento por aqui é de Segunda a Sexta das 9hs às 18hs, sábado das 9hs às 13hs.";
            
            // Criar modal de aviso
            let modal = document.getElementById('supportHoursModal');
            if (!modal) {
                modal = document.createElement('div');
                modal.id = 'supportHoursModal';
                modal.className = 'fixed inset-0 bg-black bg-opacity-50 z-[100] flex items-center justify-center';
                modal.innerHTML = `
                    <div class="bg-white rounded-lg p-6 max-w-md mx-4 shadow-xl">
                        <div class="flex items-center mb-4">
                            <div class="w-12 h-12 bg-yellow-100 rounded-full flex items-center justify-center mr-4">
                                <i class="fas fa-clock text-yellow-600 text-xl"></i>
                            </div>
                            <h3 class="text-lg font-semibold text-gray-900">Fora do Horário de Atendimento</h3>
                        </div>
                        <p class="text-gray-600 mb-6">${message}</p>
                        <button onclick="document.getElementById('supportHoursModal').remove()" 
                                class="w-full bg-blue-500 hover:bg-blue-600 text-white py-2 px-4 rounded-lg font-medium transition-colors">
                            Entendi
                        </button>
                    </div>
                `;
                document.body.appendChild(modal);
            }
        };
        
        // Global functions for support chat (called from onclick)
        window.toggleSupportChat = function() {
            
            // Força buscar o elemento na hora da execução
            const chatWindow = document.getElementById('supportChatWindow');
            
            if (chatWindow) {
                
                // Usar apenas display ao invés de classes
                if (chatWindow.style.display === 'none' || chatWindow.style.display === '') {
                    // Verificar horário de atendimento antes de abrir
                    if (!window.isSupportChatOpen()) {
                        window.showOutsideHoursMessage();
                        return;
                    }
                    
                    chatWindow.style.display = 'flex';
                    // Verificar se os setores precisam ser carregados (só se não estiverem no HTML)
                    const sectorSelect = document.getElementById('supportChatSector');
                    const currentOptions = sectorSelect ? sectorSelect.querySelectorAll('option:not([value=""])') : [];
                    if (currentOptions.length === 0) {
                        if (typeof window.loadSectors === 'function') {
                            window.loadSectors();
                        }
                    } else {
                    }
                } else {
                    chatWindow.style.display = 'none';
                    stopPolling();
                }
            } else {
                console.error('Chat window not found - element is null'); // Debug log
                
                // Debug: mostrar todos os elementos com ID
                const allIds = Array.from(document.querySelectorAll('[id]')).map(el => el.id);
            }
        };

        window.closeSupportChat = function() {
            const chatWindow = document.getElementById('supportChatWindow');
            if (chatWindow) {
                chatWindow.style.display = 'none';
                stopPolling();
            } else {
                console.error('Chat window not found'); // Debug log
            }
        };

        window.minimizeSupportChat = function() {
            const chatWindow = document.getElementById('supportChatWindow');
            if (chatWindow) {
                chatWindow.style.display = 'none';
                stopPolling();
            } else {
                console.error('Chat window not found'); // Debug log
            }
        };

        // Estado temporário para reprocessar abertura de ticket após avaliação pendente
        window.pendingSupportChatPayload = null;

        function createSupportChatRequest(formData, formElement) {
            fetch('/projects/support/chat/create/', {
                method: 'POST',
                body: formData
            })
            .then(response => {
                return response.json();
            })
            .then(data => {
                if (data.success) {
                    // Clear form
                    formElement.reset();
                    document.getElementById('categoryDiv').classList.add('hidden');
                    const cpfDiv = document.getElementById('supportCpfDiv');
                    const cpfInput = document.getElementById('supportClientCpf');
                    if (cpfDiv) cpfDiv.classList.add('hidden');
                    if (cpfInput) {
                        cpfInput.required = false;
                        cpfInput.value = '';
                    }

                    // Mostrar notificação de sucesso
                    const message = data.queue_position
                        ? `Chat criado com sucesso! Protocolo: ${data.protocol}. Você está na posição ${data.queue_position} da fila.`
                        : `Chat criado com sucesso! Protocolo: ${data.protocol}`;

                    if (typeof showToast === 'function') {
                        showToast(message, 'success');
                    } else {
                        alert(message);
                    }

                    // Switch to my chats and load the new chat
                    window.switchTab('my');
                    window.loadMyChats();
                    setTimeout(() => window.openChat(data.chat_id), 1000);
                    return;
                }

                // Fluxo especial: avaliação pendente antes de abrir novo ticket
                if (data.pending_rating_required && data.pending_chat && data.pending_chat.id) {
                    const clonedFormData = new FormData();
                    for (const [key, value] of formData.entries()) {
                        clonedFormData.append(key, value);
                    }

                    window.pendingSupportChatPayload = {
                        formData: clonedFormData,
                        formElement: formElement,
                        pendingChat: data.pending_chat
                    };
                    openPendingSupportRatingModal(data.pending_chat);
                    return;
                }

                alert('Erro ao criar chat: ' + data.error);
            })
            .catch(error => {
                console.error('Error creating chat:', error);
                alert('Erro ao criar chat de suporte');
            });
        }

        function closePendingSupportRatingModal() {
            const modal = document.getElementById('pendingSupportRatingModal');
            if (modal) {
                modal.remove();
            }
        }

        function openPendingSupportRatingModal(pendingChat) {
            closePendingSupportRatingModal();

            const modal = document.createElement('div');
            modal.id = 'pendingSupportRatingModal';
            modal.className = 'fixed inset-0 bg-black bg-opacity-50 z-[120] flex items-center justify-center p-4';
            modal.innerHTML = `
                <div class="bg-white rounded-lg shadow-xl w-full max-w-lg p-6">
                    <div class="flex items-start justify-between mb-4">
                        <h3 class="text-lg font-semibold text-gray-900">Avalie seu último atendimento</h3>
                        <button type="button" id="closePendingSupportRatingModal" class="text-gray-400 hover:text-gray-600">
                            <i class="fas fa-times"></i>
                        </button>
                    </div>
                    <p class="text-sm text-gray-600 mb-2">Antes de abrir um novo ticket, você precisa avaliar o atendimento anterior.</p>
                    <p class="text-sm text-gray-700 mb-4"><strong>Ticket:</strong> ${pendingChat.title || 'Atendimento de suporte'} ${pendingChat.protocol ? `(${pendingChat.protocol})` : ''}</p>

                    <div class="mb-4">
                        <label class="block text-sm font-medium text-gray-700 mb-2">Nota</label>
                        <div id="pendingRatingStars" class="flex items-center gap-2 text-2xl">
                            <button type="button" data-rating="1" class="pending-star text-gray-300 hover:text-yellow-400">★</button>
                            <button type="button" data-rating="2" class="pending-star text-gray-300 hover:text-yellow-400">★</button>
                            <button type="button" data-rating="3" class="pending-star text-gray-300 hover:text-yellow-400">★</button>
                            <button type="button" data-rating="4" class="pending-star text-gray-300 hover:text-yellow-400">★</button>
                            <button type="button" data-rating="5" class="pending-star text-gray-300 hover:text-yellow-400">★</button>
                        </div>
                        <p id="pendingRatingLabel" class="text-xs text-gray-500 mt-2">Selecione de 1 a 5 estrelas</p>
                    </div>

                    <div class="mb-5">
                        <label for="pendingSupportFeedback" class="block text-sm font-medium text-gray-700 mb-2">Comentário (opcional)</label>
                        <textarea id="pendingSupportFeedback" rows="3" class="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:ring-2 focus:ring-blue-500 focus:border-blue-500" placeholder="Conte como foi seu atendimento"></textarea>
                    </div>

                    <div class="flex items-center justify-end gap-2">
                        <button type="button" id="cancelPendingSupportRating" class="px-4 py-2 text-sm rounded-md border border-gray-300 text-gray-700 hover:bg-gray-50">Cancelar</button>
                        <button type="button" id="submitPendingSupportRating" class="px-4 py-2 text-sm rounded-md bg-blue-500 text-white hover:bg-blue-600">Avaliar e continuar</button>
                    </div>
                </div>
            `;

            document.body.appendChild(modal);

            let selectedRating = 0;
            const labels = {
                1: 'Muito insatisfeito',
                2: 'Insatisfeito',
                3: 'Regular',
                4: 'Satisfeito',
                5: 'Muito satisfeito'
            };

            const stars = modal.querySelectorAll('.pending-star');
            const labelEl = modal.querySelector('#pendingRatingLabel');

            function paintStars(rating) {
                stars.forEach(star => {
                    const value = Number(star.getAttribute('data-rating'));
                    star.classList.toggle('text-yellow-400', value <= rating);
                    star.classList.toggle('text-gray-300', value > rating);
                });
                labelEl.textContent = rating ? labels[rating] : 'Selecione de 1 a 5 estrelas';
            }

            stars.forEach(star => {
                star.addEventListener('click', () => {
                    selectedRating = Number(star.getAttribute('data-rating'));
                    paintStars(selectedRating);
                });
            });

            modal.querySelector('#closePendingSupportRatingModal').addEventListener('click', closePendingSupportRatingModal);
            modal.querySelector('#cancelPendingSupportRating').addEventListener('click', closePendingSupportRatingModal);

            modal.querySelector('#submitPendingSupportRating').addEventListener('click', () => {
                if (!selectedRating) {
                    if (typeof showToast === 'function') {
                        showToast('Selecione uma nota para continuar', 'error');
                    } else {
                        alert('Selecione uma nota para continuar');
                    }
                    return;
                }

                const feedback = (modal.querySelector('#pendingSupportFeedback').value || '').trim();

                fetch(`/projects/support/chat/${pendingChat.id}/rate/`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]')?.value || ''
                    },
                    body: JSON.stringify({
                        rating: selectedRating,
                        feedback: feedback
                    })
                })
                .then(response => response.json())
                .then(result => {
                    if (!result.success) {
                        throw new Error(result.error || 'Erro ao avaliar atendimento');
                    }

                    closePendingSupportRatingModal();

                    const pendingPayload = window.pendingSupportChatPayload;
                    window.pendingSupportChatPayload = null;

                    if (typeof showToast === 'function') {
                        showToast('Avaliação registrada. Abrindo seu novo ticket...', 'success');
                    }

                    if (pendingPayload && pendingPayload.formData && pendingPayload.formElement) {
                        createSupportChatRequest(pendingPayload.formData, pendingPayload.formElement);
                    }
                })
                .catch(err => {
                    console.error('Erro ao enviar avaliação pendente:', err);
                    if (typeof showToast === 'function') {
                        showToast('Não foi possível registrar a avaliação: ' + err.message, 'error');
                    } else {
                        alert('Não foi possível registrar a avaliação: ' + err.message);
                    }
                });
            });
        }

        function escapeHtml(value) {
            return String(value ?? '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#039;');
        }

        window.transferSectorsLoaded = false;

        window.loadTransferSectors = function() {
            if (window.transferSectorsLoaded) return;

            const sendingSelect = document.getElementById('transferSendingSector');
            const receivingSelect = document.getElementById('transferReceivingSector');
            if (!sendingSelect || !receivingSelect) return;

            fetch('/projects/support/transfer/sectors/')
                .then(response => response.json())
                .then(data => {
                    if (!data.success) throw new Error(data.error || 'Erro ao carregar setores');

                    const options = ['<option value="">Selecione o setor</option>']
                        .concat(data.sectors.map(sector => `<option value="${sector.id}">${escapeHtml(sector.name)}</option>`))
                        .join('');
                    sendingSelect.innerHTML = options;
                    receivingSelect.innerHTML = options;
                    window.transferSectorsLoaded = true;
                })
                .catch(error => {
                    console.error('Erro ao carregar setores de transferência:', error);
                    if (typeof showToast === 'function') showToast('Erro ao carregar setores de transferência', 'error');
                });
        };

        window.loadTransferUsersBySector = function(sectorId, selectId) {
            const userSelect = document.getElementById(selectId);
            if (!userSelect) return;

            userSelect.innerHTML = '<option value="">Selecione o usuário</option>';
            userSelect.disabled = true;

            if (!sectorId) return;

            fetch(`/projects/support/transfer/sectors/${sectorId}/users/`)
                .then(response => response.json())
                .then(data => {
                    if (!data.success) throw new Error(data.error || 'Erro ao carregar usuários');

                    if (!data.users.length) {
                        userSelect.innerHTML = '<option value="">Nenhum usuário ativo neste setor</option>';
                        return;
                    }

                    userSelect.innerHTML = '<option value="">Selecione o usuário</option>' + data.users.map(user => {
                        const label = `${user.name}${user.hierarchy ? ' - ' + user.hierarchy : ''}`;
                        return `<option value="${user.id}">${escapeHtml(label)}</option>`;
                    }).join('');
                    userSelect.disabled = false;
                })
                .catch(error => {
                    console.error('Erro ao carregar usuários de transferência:', error);
                    userSelect.innerHTML = '<option value="">Erro ao carregar usuários</option>';
                });
        };

        function transferStatusClass(status) {
            switch (status) {
                case 'AGUARDANDO_RECEBIMENTO': return 'bg-yellow-100 text-yellow-800';
                case 'ACEITA': return 'bg-green-100 text-green-800';
                case 'RECUSADA': return 'bg-red-100 text-red-800';
                case 'CANCELADA': return 'bg-gray-100 text-gray-700';
                default: return 'bg-gray-100 text-gray-700';
            }
        }

        function updateSupportTransferBadge(transfers) {
            const badge = document.getElementById('supportChatBadge');
            if (!badge || !Array.isArray(transfers)) return;

            const pendingForMe = transfers.filter(item => item.can_respond && item.status === 'AGUARDANDO_RECEBIMENTO').length;
            if (pendingForMe > 0) {
                badge.textContent = pendingForMe > 9 ? '9+' : pendingForMe;
                badge.classList.remove('hidden');
            } else {
                badge.classList.add('hidden');
            }
        }

        window.renderTransferRequests = function(transfers) {
            const list = document.getElementById('transferRequestsList');
            if (!list) return;

            if (!transfers.length) {
                list.innerHTML = '<div class="text-center text-gray-500 text-sm py-4">Nenhuma transferência encontrada</div>';
                updateSupportTransferBadge([]);
                return;
            }

            list.innerHTML = transfers.map(transfer => {
                const canRespond = transfer.can_respond && transfer.status === 'AGUARDANDO_RECEBIMENTO';
                const canCancel = transfer.can_cancel;
                const notes = transfer.response_notes
                    ? `<p class="text-xs text-gray-600 mt-2"><strong>Observação:</strong> ${escapeHtml(transfer.response_notes)}</p>`
                    : '';
                const responseInfo = transfer.responded_at
                    ? `<p class="text-xs text-gray-500 mt-1">Respondido por ${escapeHtml(transfer.responded_by || '-')} em ${escapeHtml(transfer.responded_at)}</p>`
                    : '<p class="text-xs text-yellow-700 mt-1"><i class="fas fa-clock mr-1"></i>Aguardando resposta da loja que irá receber</p>';

                const actions = canRespond
                    ? `
                        <div class="mt-3 space-y-2">
                            <textarea id="transferNotes-${transfer.id}" rows="2" class="w-full px-2 py-1 border border-gray-300 rounded-md text-xs" placeholder="Observação opcional"></textarea>
                            <div class="flex gap-2">
                                <button type="button" onclick="window.respondTransfer(${transfer.id}, 'ACEITAR')" class="flex-1 bg-green-600 hover:bg-green-700 text-white text-xs py-1.5 rounded-md">
                                    <i class="fas fa-check mr-1"></i>Aceitar
                                </button>
                                <button type="button" onclick="window.respondTransfer(${transfer.id}, 'RECUSAR')" class="flex-1 bg-red-600 hover:bg-red-700 text-white text-xs py-1.5 rounded-md">
                                    <i class="fas fa-times mr-1"></i>Recusar
                                </button>
                            </div>
                        </div>
                    `
                    : (canCancel ? `
                        <button type="button" onclick="window.respondTransfer(${transfer.id}, 'CANCELAR')" class="mt-3 w-full bg-gray-100 hover:bg-gray-200 text-gray-700 text-xs py-1.5 rounded-md">
                            <i class="fas fa-ban mr-1"></i>Cancelar solicitação
                        </button>
                    ` : '');

                return `
                    <div class="border border-gray-200 rounded-lg p-3 bg-white shadow-sm">
                        <div class="flex items-start justify-between gap-2">
                            <div class="min-w-0">
                                <h5 class="text-sm font-semibold text-gray-900 truncate">${escapeHtml(transfer.product_name)}</h5>
                                <p class="text-xs text-gray-500 font-mono">IMEI: ${escapeHtml(transfer.imei)}</p>
                                ${transfer.faturamento_87 ? `<p class="text-xs text-gray-500 font-mono">Fornecimento 87: ${escapeHtml(transfer.faturamento_87)}</p>` : ''}
                                ${transfer.nf_number ? `<p class="text-xs text-gray-500 font-mono">NF: ${escapeHtml(transfer.nf_number)}</p>` : ''}
                            </div>
                            <span class="text-[11px] px-2 py-1 rounded-full whitespace-nowrap ${transferStatusClass(transfer.status)}">${escapeHtml(transfer.status_display)}</span>
                        </div>
                        <div class="mt-2 grid grid-cols-1 gap-1 text-xs text-gray-700">
                            <p><strong>Envia:</strong> ${escapeHtml(transfer.sending_sector.name)} · ${escapeHtml(transfer.sending_manager.name)}</p>
                            <p><strong>Recebe:</strong> ${escapeHtml(transfer.receiving_sector.name)} · ${escapeHtml(transfer.receiving_manager.name)}</p>
                            <p class="text-gray-500">Criado por ${escapeHtml(transfer.created_by)} em ${escapeHtml(transfer.created_at)}</p>
                        </div>
                        ${responseInfo}
                        ${notes}
                        ${actions}
                    </div>
                `;
            }).join('');

            updateSupportTransferBadge(transfers);
        };

        window.loadTransferRequests = function() {
            const list = document.getElementById('transferRequestsList');
            if (list) {
                list.innerHTML = '<div class="text-center text-gray-500 text-sm py-4"><i class="fas fa-spinner fa-spin mr-1"></i>Carregando transferências...</div>';
            }

            fetch('/projects/support/transfer/list/')
                .then(response => response.json())
                .then(data => {
                    if (!data.success) throw new Error(data.error || 'Erro ao carregar transferências');
                    window.renderTransferRequests(data.transfers || []);
                })
                .catch(error => {
                    console.error('Erro ao carregar transferências:', error);
                    if (list) list.innerHTML = '<div class="text-center text-red-500 text-sm py-4">Erro ao carregar transferências</div>';
                });
        };

        window.respondTransfer = function(transferId, action) {
            const notesInput = document.getElementById(`transferNotes-${transferId}`);
            const formData = new FormData();
            formData.append('action', action);
            formData.append('notes', notesInput ? notesInput.value : '');
            formData.append('csrfmiddlewaretoken', document.querySelector('[name=csrfmiddlewaretoken]')?.value || '');

            fetch(`/projects/support/transfer/${transferId}/respond/`, {
                method: 'POST',
                body: formData
            })
            .then(response => response.json())
            .then(data => {
                if (!data.success) throw new Error(data.error || 'Erro ao atualizar transferência');
                if (typeof showToast === 'function') showToast(data.message || 'Transferência atualizada', 'success');
                window.loadTransferRequests();
            })
            .catch(error => {
                console.error('Erro ao responder transferência:', error);
                alert(error.message);
            });
        };

        // Debug function to test chat functionality
        window.testSupportChat = function() {
            const chatToggle = document.getElementById('supportChatToggle');
            const chatWindow = document.getElementById('supportChatWindow');
            
            
            if (chatToggle && chatWindow) {
                // Testar diretamente
                chatWindow.style.display = chatWindow.style.display === 'none' ? 'flex' : 'none';
            } else {
                console.error('Missing elements - check HTML structure');
                if (!chatToggle) console.error('Chat toggle button not found');
                if (!chatWindow) console.error('Chat window not found');
            }
        };
        
        // Função alternativa mais direta
        window.forceToggleChat = function() {
            const chatWindow = document.getElementById('supportChatWindow');
            if (chatWindow) {
                const isVisible = chatWindow.style.display === 'flex';
                chatWindow.style.display = isVisible ? 'none' : 'flex';
            } else {
                alert('Chat window not found!');
            }
        };

        // Support Chat Widget JavaScript
        document.addEventListener('DOMContentLoaded', function() {
            
            const chatToggle = document.getElementById('supportChatToggle');
            const chatWindow = document.getElementById('supportChatWindow');
            const chatClose = document.getElementById('supportChatClose');
            const chatMinimize = document.getElementById('supportChatMinimize');
            const newChatTab = document.getElementById('newChatTab');
            const myChatTab = document.getElementById('myChatTab');
            const transferChatTab = document.getElementById('transferChatTab');
            const newChatForm = document.getElementById('newChatForm');
            const myChatsList = document.getElementById('myChatsList');
            const transferRequestsView = document.getElementById('transferRequestsView');
            const activeChatView = document.getElementById('activeChatView');
            const backToChatList = document.getElementById('backToChatList');


            // currentChatId já declarado no escopo global
            let isMinimized = false;

            // Toggle chat window (backup event listener)
            if (chatToggle) {
                chatToggle.addEventListener('click', function(e) {
                    // Prevent double triggering if onclick is also defined
                    if (e.target.onclick) return;
                    
                    if (isMinimized) {
                        chatWindow.classList.remove('hidden');
                        isMinimized = false;
                    } else {
                        chatWindow.classList.toggle('hidden');
                    }
                });
            }

            // Close chat
            if (chatClose) {
                chatClose.addEventListener('click', function() {
                    chatWindow.style.display = 'none';
                    isMinimized = false;
                });
            }

            // Minimize chat
            if (chatMinimize) {
                chatMinimize.addEventListener('click', function() {
                    chatWindow.style.display = 'none';
                    isMinimized = true;
                });
            }

            // Tab switching
            if (newChatTab) {
                newChatTab.addEventListener('click', function() {
                    window.switchTab('new');
                });
            }

            if (myChatTab) {
                myChatTab.addEventListener('click', function() {
                    window.switchTab('my');
                    window.loadMyChats();
                });
            } else {
                console.error('myChatTab button not found!');
            }

            if (transferChatTab) {
                transferChatTab.addEventListener('click', function() {
                    window.switchTab('transfer');
                });
            }

            const transferSendingSector = document.getElementById('transferSendingSector');
            const transferReceivingSector = document.getElementById('transferReceivingSector');
            if (transferSendingSector) {
                transferSendingSector.addEventListener('change', function() {
                    window.loadTransferUsersBySector(this.value, 'transferSendingManager');
                });
            }
            if (transferReceivingSector) {
                transferReceivingSector.addEventListener('change', function() {
                    window.loadTransferUsersBySector(this.value, 'transferReceivingManager');
                });
            }

            const createTransferForm = document.getElementById('createTransferForm');
            if (createTransferForm) {
                createTransferForm.addEventListener('submit', function(e) {
                    e.preventDefault();

                    const formData = new FormData();
                    formData.append('sending_sector_id', document.getElementById('transferSendingSector').value);
                    formData.append('sending_manager_id', document.getElementById('transferSendingManager').value);
                    formData.append('receiving_sector_id', document.getElementById('transferReceivingSector').value);
                    formData.append('receiving_manager_id', document.getElementById('transferReceivingManager').value);
                    formData.append('imei', document.getElementById('transferImei').value.trim());
                    formData.append('product_name', document.getElementById('transferProductName').value.trim());
                    formData.append('faturamento_87', document.getElementById('transferFaturamento87').value.trim());
                    formData.append('nf_number', document.getElementById('transferNfNumber').value.trim());
                    formData.append('csrfmiddlewaretoken', document.querySelector('[name=csrfmiddlewaretoken]')?.value || '');

                    fetch('/projects/support/transfer/create/', {
                        method: 'POST',
                        body: formData
                    })
                    .then(response => response.json())
                    .then(data => {
                        if (!data.success) throw new Error(data.error || 'Erro ao criar transferência');
                        this.reset();
                        const sendingManager = document.getElementById('transferSendingManager');
                        const receivingManager = document.getElementById('transferReceivingManager');
                        sendingManager.innerHTML = '<option value="">Selecione o usuário</option>';
                        receivingManager.innerHTML = '<option value="">Selecione o usuário</option>';
                        sendingManager.disabled = true;
                        receivingManager.disabled = true;
                        if (typeof showToast === 'function') {
                            showToast(data.message || 'Transferência criada', 'success');
                        }
                        window.loadTransferRequests();
                    })
                    .catch(error => {
                        console.error('Erro ao criar transferência:', error);
                        alert(error.message);
                    });
                });
            }

            if (typeof window.loadTransferRequests === 'function') {
                window.loadTransferRequests();
            }

            // Create new support chat
            document.getElementById('createSupportChatForm').addEventListener('submit', function(e) {
                e.preventDefault();
                
                
                const sectorSelect = document.getElementById('supportChatSector');
                const categorySelect = document.getElementById('supportChatCategory');
                const messageInput = document.getElementById('supportChatMessage');
                const cpfInput = document.getElementById('supportClientCpf');
                

                // Validar CPF no frontend quando a categoria exigir
                const selectedCategory = categorySelect.options[categorySelect.selectedIndex];
                const requiresCpf = selectedCategory && selectedCategory.dataset.requestCustomerCpf === 'true';
                if (requiresCpf) {
                    const cpfValue = (cpfInput?.value || '').replace(/\D/g, '');
                    if (cpfValue.length !== 11) {
                        if (typeof showToast === 'function') {
                            showToast('Informe um CPF válido do cliente para esta categoria.', 'error');
                        } else {
                            alert('Informe um CPF válido do cliente para esta categoria.');
                        }
                        return;
                    }
                }
                
                // Create title based on sector and category
                const sectorText = sectorSelect.options[sectorSelect.selectedIndex]?.text || '';
                const categoryText = categorySelect.options[categorySelect.selectedIndex]?.text || '';
                const title = `${sectorText} - ${categoryText}`;
                
                const formData = new FormData();
                formData.append('title', title);
                formData.append('sector_id', sectorSelect.value);
                formData.append('category_id', categorySelect.value);
                formData.append('message', messageInput.value);
                formData.append('client_cpf', cpfInput ? cpfInput.value : '');
                formData.append('csrfmiddlewaretoken', document.querySelector('[name=csrfmiddlewaretoken]').value);

                createSupportChatRequest(formData, this);
            });

            // Load my chats
            window.loadMyChats = function() {
                fetch('/projects/support/chats/')
                .then(response => {
                    return response.json();
                })
                .then(data => {
                    if (data.success) {
                        const chatList = document.getElementById('supportChatList');
                        chatList.innerHTML = '';
                        
                        if (data.chats.length === 0) {
                            chatList.innerHTML = '<div class="text-center text-gray-500 text-sm py-4">Nenhum chat encontrado</div>';
                            return;
                        }

                        data.chats.forEach(chat => {
                            const chatItem = document.createElement('div');
                            chatItem.className = 'p-2 border border-gray-200 rounded-md mb-2 cursor-pointer hover:bg-gray-50';
                            
                            // Mostrar posição na fila se aplicável
                            let queueInfo = '';
                            if (chat.queue_position && ['AGUARDANDO', 'ABERTO'].includes(chat.status_code)) {
                                queueInfo = `<span class="text-xs text-yellow-600"><i class="fas fa-clock mr-1"></i>${chat.queue_position}º na fila</span>`;
                            }
                            
                            chatItem.innerHTML = `
                                <div class="flex items-center justify-between mb-1">
                                    <h5 class="text-sm font-medium text-gray-900 truncate flex-1">${chat.title}</h5>
                                    <span class="text-xs px-2 py-1 rounded-full ${getStatusColor(chat.status_code)}">${chat.status}</span>
                                </div>
                                ${chat.protocol ? `<p class="text-xs text-blue-600 font-mono mb-1">📋 ${chat.protocol}</p>` : ''}
                                <p class="text-xs text-gray-600 truncate">${chat.last_message}</p>
                                <div class="flex items-center justify-between mt-1">
                                    <span class="text-xs text-gray-500">${chat.updated_at}</span>
                                    ${queueInfo}
                                    <span class="text-xs px-1 py-0.5 rounded ${getPriorityColor(chat.priority)}">${chat.priority}</span>
                                </div>
                            `;
                            chatItem.addEventListener('click', () => window.openChat(chat.id));
                            chatList.appendChild(chatItem);
                        });
                    } else {
                        console.error('Error in response:', data);
                    }
                })
                .catch(error => {
                    console.error('Error loading chats:', error);
                });
            };

            function getStatusColor(status) {
                switch (status) {
                    case 'AGUARDANDO': return 'bg-purple-100 text-purple-800';
                    case 'ABERTO': return 'bg-blue-100 text-blue-800';
                    case 'EM_ANDAMENTO': return 'bg-yellow-100 text-yellow-800';
                    case 'RESOLVIDO': return 'bg-green-100 text-green-800';
                    case 'FECHADO': return 'bg-gray-100 text-gray-800';
                    default: return 'bg-gray-100 text-gray-800';
                }
            }

            function getPriorityColor(priority) {
                switch (priority) {
                    case 'Baixa': return 'bg-green-100 text-green-800';
                    case 'Média': return 'bg-yellow-100 text-yellow-800';
                    case 'Alta': return 'bg-orange-100 text-orange-800';
                    case 'Urgente': return 'bg-red-100 text-red-800';
                    default: return 'bg-gray-100 text-gray-800';
                }
            }

            // Open specific chat
            window.openChat = function(chatId) {
                currentChatId = chatId;
                lastMessageId = 0;
                
                fetch(`/projects/support/chat/${chatId}/`)
                .then(response => {
                    return response.json();
                })
                .then(data => {
                    if (data.success) {
                        // Update chat header
                        document.getElementById('activeChatTitle').textContent = data.chat.title;
                        document.getElementById('activeChatStatus').textContent = `Status: ${data.chat.get_status_display}${data.chat.assigned_to ? ' | Atendente: ' + data.chat.assigned_to.get_full_name : ''}`;
                        
                        // Mostrar protocolo se existir
                        const protocolEl = document.getElementById('activeChatProtocol');
                        if (data.chat.protocol) {
                            protocolEl.textContent = `Protocolo: ${data.chat.protocol}`;
                        } else {
                            protocolEl.textContent = '';
                        }
                        
                        // Verificar e mostrar posição na fila
                        const queueDiv = document.getElementById('queuePositionDiv');
                        const queueText = document.getElementById('queuePositionText');
                        if (data.chat.queue_position && ['AGUARDANDO', 'ABERTO'].includes(data.chat.status)) {
                            queueText.textContent = `Posição na fila: ${data.chat.queue_position}º`;
                            queueDiv.classList.remove('hidden');
                        } else {
                            queueDiv.classList.add('hidden');
                        }
                        
                        // Load messages
                        const messagesContainer = document.getElementById('activeChatMessages');
                        messagesContainer.innerHTML = '';
                        
                        data.messages.forEach(msg => {
                            appendMessage(messagesContainer, msg);
                            if (msg.id > lastMessageId) {
                                lastMessageId = msg.id;
                            }
                        });

                        // Scroll to bottom
                        messagesContainer.scrollTop = messagesContainer.scrollHeight;
                        
                        // Show chat view
                        const myChatsList = document.getElementById('myChatsList');
                        const activeChatView = document.getElementById('activeChatView');
                        myChatsList.classList.add('hidden');
                        activeChatView.classList.remove('hidden');
                        
                        // Iniciar polling para tempo real
                        startPolling(chatId);
                        
                    } else {
                        console.error('Error in chat response:', data);
                    }
                })
                .catch(error => {
                    console.error('Error loading chat:', error);
                });
            };

            // Back to chat list
            if (backToChatList) {
                backToChatList.addEventListener('click', function() {
                    const activeChatView = document.getElementById('activeChatView');
                    const myChatsList = document.getElementById('myChatsList');
                    activeChatView.classList.add('hidden');
                    myChatsList.classList.remove('hidden');
                    currentChatId = null;
                    stopPolling();
                    clearFilePreview();
                });
            }

            // Send message (com suporte a arquivos)
            const sendMessageForm = document.getElementById('sendMessageForm');
            if (sendMessageForm) {
                sendMessageForm.addEventListener('submit', function(e) {
                    e.preventDefault();
                    
                    
                    if (!currentChatId) {
                        console.error('[Envio] Nenhum chat ativo');
                        return;
                    }
                    
                    const messageInput = document.getElementById('messageInput');
                    const message = messageInput.value.trim();
                    
                    
                    // Se não tem mensagem nem arquivo nem imagem colada, não enviar
                    if (!message && !selectedFile && !window.pastedImageFile) {
                        return;
                    }
                    
                    const formData = new FormData();
                    formData.append('message', message || '');
                    formData.append('csrfmiddlewaretoken', document.querySelector('[name=csrfmiddlewaretoken]').value);
                    
                    // URL diferente se tem arquivo
                    let url = `/projects/support/chat/${currentChatId}/send/`;
                    if (selectedFile) {
                        formData.append('file', selectedFile);
                        url = `/projects/support/chat/${currentChatId}/upload/`;
                    } else if (window.pastedImageFile) {
                        formData.append('file', window.pastedImageFile);
                        formData.append('message', message || '🖼️ Imagem');
                        url = `/projects/support/chat/${currentChatId}/upload/`;
                    }


                    fetch(url, {
                        method: 'POST',
                        body: formData
                    })
                    .then(response => {
                        return response.json();
                    })
                    .then(data => {
                        if (data.success) {
                            // Add message to chat
                            const messagesContainer = document.getElementById('activeChatMessages');
                            if (messagesContainer) {
                                appendMessage(messagesContainer, data.message);
                                messagesContainer.scrollTop = messagesContainer.scrollHeight;
                            }
                            
                            // Atualizar lastMessageId
                            if (data.message.id > lastMessageId) {
                                lastMessageId = data.message.id;
                            }
                        
                            // Clear input and file
                            messageInput.value = '';
                            if (window.clearFilePreview) window.clearFilePreview();
                            if (window.clearPastedImage) window.clearPastedImage();
                            
                        } else {
                            console.error('[Envio] Erro no envio:', data.error);
                            alert('Erro ao enviar mensagem: ' + data.error);
                        }
                    })
                    .catch(error => {
                        console.error('[Envio] Erro na requisição:', error);
                        alert('Erro ao enviar mensagem');
                    });
                });
            } else {
                console.error('[Envio] Formulário sendMessageForm não encontrado');
            }
        });

        // Load available sectors (now pre-loaded from backend)
        window.loadSectors = function() {
            const sectorSelect = document.getElementById('supportChatSector');
            
            if (!sectorSelect) {
                console.error('Elemento supportChatSector não encontrado!');
                return;
            }
            
            // Setores já estão pré-carregados no template, mas podemos verificar se precisam ser atualizados
            if (window.userSupportSectors && window.userSupportSectors.length > 0) {
                // Os setores já estão no HTML, apenas verificamos
                const currentOptions = sectorSelect.querySelectorAll('option:not([value=""])');
                
                if (currentOptions.length === 0) {
                    // Se por algum motivo não estiver no HTML, adiciona via JS
                    window.userSupportSectors.forEach(sector => {
                        const option = document.createElement('option');
                        option.value = sector.id;
                        option.textContent = sector.name;
                        sectorSelect.appendChild(option);
                    });
                }
            } else {
                console.warn('Nenhum setor pré-carregado, tentando buscar da API');
                // Fallback: tentar buscar da API
                fetch('/projects/support/sectors/')
                    .then(response => {
                        return response.json();
                    })
                    .then(data => {
                        if (data.success) {
                            sectorSelect.innerHTML = '<option value="">Selecione o setor</option>';
                            
                            data.sectors.forEach(sector => {
                                const option = document.createElement('option');
                                option.value = sector.id;
                                option.textContent = sector.name;
                                sectorSelect.appendChild(option);
                            });
                        } else {
                            console.error('Erro na resposta da API:', data);
                        }
                    })
                    .catch(error => {
                        console.error('Error loading sectors from API:', error);
                    });
            }
        };

        // Load categories based on selected sector
        window.loadSectorCategories = function(sectorId) {
            const categoryDiv = document.getElementById('categoryDiv');
            const categorySelect = document.getElementById('supportChatCategory');
            const cpfDiv = document.getElementById('supportCpfDiv');
            const cpfInput = document.getElementById('supportClientCpf');
            const queueInfoDiv = document.getElementById('queueInfoDiv');
            const queueInfoText = document.getElementById('queueInfoText');
            
            if (!categoryDiv || !categorySelect) {
                console.error('Elementos de categoria não encontrados!');
                return;
            }
            
            if (!sectorId) {
                categoryDiv.classList.add('hidden');
                categorySelect.innerHTML = '<option value="">Selecione o assunto</option>';
                if (cpfDiv) cpfDiv.classList.add('hidden');
                if (cpfInput) {
                    cpfInput.required = false;
                    cpfInput.value = '';
                }
                if (queueInfoDiv) queueInfoDiv.classList.add('hidden');
                return;
            }
            
            
            // Resetar o estilo do queueInfoDiv para o padrão
            if (queueInfoDiv) {
                queueInfoDiv.className = 'hidden bg-blue-50 border border-blue-200 rounded-md p-3';
                if (queueInfoText && queueInfoText.parentElement) {
                    queueInfoText.parentElement.className = 'flex items-center text-blue-700 text-sm';
                }
            }
            
            // Buscar informações da fila do setor
            fetch(`/projects/support/queue-status/?sector_id=${sectorId}`)
                .then(response => response.json())
                .then(data => {
                    if (data.success && queueInfoDiv && queueInfoText) {
                        // Sempre mostrar a fila, mesmo se não houver dados
                        if (data.queue && data.queue.length > 0) {
                            const sectorQueue = data.queue[0];
                            if (sectorQueue.waiting > 0) {
                                queueInfoText.innerHTML = `<strong>${sectorQueue.waiting}</strong> pessoa(s) aguardando neste setor`;
                                queueInfoDiv.className = 'bg-yellow-50 border border-yellow-200 rounded-md p-3';
                                queueInfoText.parentElement.className = 'flex items-center text-yellow-700 text-sm';
                            } else {
                                queueInfoText.innerHTML = `<i class="fas fa-check-circle mr-1"></i> Nenhuma pessoa na fila - atendimento imediato!`;
                                queueInfoDiv.className = 'bg-green-50 border border-green-200 rounded-md p-3';
                                queueInfoText.parentElement.className = 'flex items-center text-green-700 text-sm';
                            }
                        } else {
                            queueInfoText.innerHTML = `<i class="fas fa-check-circle mr-1"></i> Nenhuma pessoa na fila - atendimento imediato!`;
                            queueInfoDiv.className = 'bg-green-50 border border-green-200 rounded-md p-3';
                            queueInfoText.parentElement.className = 'flex items-center text-green-700 text-sm';
                        }
                        queueInfoDiv.classList.remove('hidden');
                    }
                })
                .catch(error => {
                    console.error('Erro ao buscar fila:', error);
                    // Mostrar fila vazia em caso de erro
                    if (queueInfoDiv && queueInfoText) {
                        queueInfoText.innerHTML = `Não foi possível verificar a fila`;
                        queueInfoDiv.className = 'bg-gray-50 border border-gray-200 rounded-md p-3';
                        queueInfoText.parentElement.className = 'flex items-center text-gray-600 text-sm';
                        queueInfoDiv.classList.remove('hidden');
                    }
                });
            
            fetch(`/projects/support/sectors/${sectorId}/categories/`)
                .then(response => {
                    if (!response.ok) {
                        throw new Error(`HTTP error! status: ${response.status}`);
                    }
                    return response.json();
                })
                .then(data => {
                    if (data.success) {
                        categorySelect.innerHTML = '<option value="">Selecione o assunto</option>';
                        
                        if (data.categories && data.categories.length > 0) {
                            data.categories.forEach(category => {
                                const option = document.createElement('option');
                                option.value = category.id;
                                option.textContent = category.name;
                                option.dataset.requestCustomerCpf = category.request_customer_cpf ? 'true' : 'false';
                                categorySelect.appendChild(option);
                            });
                            
                            categoryDiv.classList.remove('hidden');
                        } else {
                            console.warn('Nenhuma categoria encontrada para este setor');
                            categoryDiv.classList.add('hidden');
                            alert('Nenhuma categoria disponível para este setor. Por favor, contate o administrador.');
                        }
                    } else {
                        console.error('Erro na resposta de categorias:', data);
                        alert('Erro ao carregar categorias: ' + (data.error || 'Erro desconhecido'));
                    }
                })
                .catch(error => {
                    console.error('Error loading categories:', error);
                    alert('Erro ao carregar categorias. Verifique sua conexão.');
                });
        };

        // Alterna campo CPF conforme configuração da categoria
        window.handleSupportCategoryChange = function() {
            const categorySelect = document.getElementById('supportChatCategory');
            const cpfDiv = document.getElementById('supportCpfDiv');
            const cpfInput = document.getElementById('supportClientCpf');
            if (!categorySelect || !cpfDiv || !cpfInput) return;

            const selectedOption = categorySelect.options[categorySelect.selectedIndex];
            const requiresCpf = selectedOption && selectedOption.dataset.requestCustomerCpf === 'true';

            if (requiresCpf) {
                cpfDiv.classList.remove('hidden');
                cpfInput.required = true;
            } else {
                cpfDiv.classList.add('hidden');
                cpfInput.required = false;
                cpfInput.value = '';
            }
        };
        
        // Helper functions
        function getTimeAgo(dateString) {
            const now = new Date();
            const date = new Date(dateString);
            const diff = now - date;
            
            const minutes = Math.floor(diff / 60000);
            const hours = Math.floor(diff / 3600000);
            const days = Math.floor(diff / 86400000);
            
            if (minutes < 1) return 'Agora';
            if (minutes < 60) return `${minutes}m`;
            if (hours < 24) return `${hours}h`;
            if (days < 7) return `${days}d`;
            
            return date.toLocaleDateString('pt-BR', { 
                day: '2-digit', 
                month: '2-digit',
                hour: '2-digit',
                minute: '2-digit'
            });
        }
        
        function minimizeTaskChat() {
            // Could implement minimization functionality here
            const modal = document.querySelector('.fixed.inset-0');
            if (modal) {
                modal.style.display = 'none';
                // Could add to a minimized chat list
            }
        }
        
        // Bolinha de não lidas do E-mail no menu (a tela do e-mail também chama).
        window.rcEmailBadge = function (n) {
            const el = document.getElementById('rc-email-badge');
            if (!el) return;
            n = Number(n) || 0;
            el.textContent = n > 99 ? '99+' : String(n);
            el.classList.toggle('hidden', n === 0);
        };
        (function () {
            const el = document.getElementById('rc-email-badge');
            if (!el || el.dataset.atualizar !== '1') return;
            const pedir = () => fetch(window.RC_URL_WEBMAIL_CONTADOR, {headers: {'X-Requested-With': 'XMLHttpRequest'}})
                .then(r => r.json()).then(d => { if (d && d.nao_lidas != null) window.rcEmailBadge(d.nao_lidas); })
                .catch(() => {});
            if (document.readyState === 'complete') setTimeout(pedir, 300);
            else window.addEventListener('load', () => setTimeout(pedir, 300), {once: true});
        })();

        function showToast(message, type = 'info') {
            // Simple toast implementation
            const toast = document.createElement('div');
            toast.className = `fixed bottom-4 right-4 z-50 px-4 py-2 rounded-lg text-white transition-all duration-300 ${
                type === 'error' ? 'bg-red-500' : type === 'success' ? 'bg-green-500' : 'bg-blue-500'
            }`;
            toast.textContent = message;
            document.body.appendChild(toast);
            
            setTimeout(() => {
                toast.style.opacity = '0';
                toast.style.transform = 'translateY(100%)';
                setTimeout(() => document.body.removeChild(toast), 300);
            }, 3000);
        }
        
        // Debug: Log available global functions
    
