/* Extraído de templates/base.html (01/12/2026) para o navegador guardar em cache.
 * Carregado no mesmo ponto da página, sem defer: a ordem de execução é a mesma de antes.
 * Não use tags do Django aqui (este arquivo não passa pelo template). */
    (function () {
        function wrapTables() {
            // '.fc' = FullCalendar: seus grids internos usam <table> com scrollers
            // próprios — embrulhá-los quebra o calendário (min-width: max-content).
            var SCROLL_ANCESTOR = '.fc, .rc-table-scroll, .overflow-x-auto, .overflow-auto, .overflow-scroll, .table-responsive';
            document.querySelectorAll('main table, .page-content table, [class*="content"] table, table').forEach(function (table) {
                // Já está dentro de um container rolável? Não mexe.
                if (table.closest(SCROLL_ANCESTOR)) return;
                // Evita reprocessar.
                if (table.dataset.rcWrapped === '1') return;
                var wrapper = document.createElement('div');
                wrapper.className = 'rc-table-scroll';
                table.parentNode.insertBefore(wrapper, table);
                wrapper.appendChild(table);
                table.dataset.rcWrapped = '1';
            });
        }
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', wrapTables);
        } else {
            wrapTables();
        }
        // Reaplica em conteúdo carregado dinamicamente (ex.: dropdowns/AJAX).
        window.rcWrapTables = wrapTables;
    })();
    
