/**
 * ORDEM à mão (o "pedido" da Validação Base × Esteira, /fibras/validacao/ da web — só quem tem a Validação):
 * confirmar o vínculo, rejeitar a ORDEM, vincular outra (as sugestões do motor: mesma loja, caracteres e dias de
 * diferença), desfazer os ajustes e comentar. ORDEM vinculada à mão manda: o cruzamento não refaz.
 * Cada ajuste (menos o comentário) recruza com os mesmos parâmetros, como na web.
 */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Aviso, COR_FIBRAS, Dado, Secao } from '@/components/modulos/fibras/pecas';
import { Botao, Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAjustarOrdem, usePedidoValidacao } from '@/hooks/modulos/fibras';
import { mensagemDoErro } from '@/services/api';
import type { AcaoOrdem, PedidoValidacao } from '@/services/modulos/fibras';

export default function OrdemFibra() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const pk = Number(id) || 0;
  const pedido = usePedidoValidacao(pk);
  const p = pedido.data;
  return (
    <TelaModulo
      titulo="ORDEM à mão"
      subtitulo={p ? `${p.venda.cliente || 'Venda'} · ${p.venda.filial}` : undefined}
      esqueleto="detalhe"
      carregando={pedido.isPending}
      erro={pedido.isError && !p ? pedido.error : undefined}
      aoAtualizar={() => void pedido.refetch()}
      atualizando={pedido.isRefetching}>
      {p ? <Pedido p={p} pk={pk} /> : null}
    </TelaModulo>
  );
}

function Pedido({ p, pk }: { p: PedidoValidacao; pk: number }) {
  const ajustar = useAjustarOrdem(pk);
  const [ordem, setOrdem] = useState('');
  const [comentario, setComentario] = useState(p.comentario);

  function fazer(acao: AcaoOrdem, extra: { ordem?: string; comentario?: string } = {}, confirmar?: string) {
    const ir = async () => {
      try {
        const r = await ajustar.mutateAsync({ acao, ...extra });
        if (acao === 'vincular') setOrdem('');
        Alert.alert('Pronto', r.mensagem);
      } catch (e) {
        Alert.alert('Não deu certo', mensagemDoErro(e));
      }
    };
    if (confirmar) Alert.alert(confirmar, 'Refaz o cruzamento com os mesmos parâmetros (pode levar um minuto).', [{ text: 'Voltar', style: 'cancel' }, { text: 'Confirmar', onPress: () => void ir() }]);
    else void ir();
  }

  const iOrdem = p.sugestoes.colunas.indexOf('ORDEM');
  const ocupado = ajustar.isPending;

  return (
    <>
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={p.status || 'Sem cruzamento'} cor={p.status === 'Não localizada' ? estado.perigo : estado.info} />
        <Selo texto={`Assertividade ${p.assertividade}`} cor={p.assertividade === 'Alta' ? estado.sucesso : estado.alerta} ponto={false} />
        {p.manual ? <Selo texto="Vínculo à mão" cor={COR_FIBRAS} /> : null}
      </View>

      <Secao titulo="Venda (Base de Vendas)" icone="receipt-outline">
        <Dado rotulo="Data" valor={p.venda.data} />
        <Dado rotulo="Vendedor" valor={p.venda.vendedor} />
        <Dado rotulo="Protocolo" valor={p.venda.protocolo ? `${p.venda.protocolo}${p.venda.formato ? ` (${p.venda.formato})` : ''}` : ''} />
        <Dado rotulo="Loja (ADABAS)" valor={[p.venda.adabas, p.venda.loja].filter(Boolean).join(' · ')} />
        <Dado rotulo="Endereço" valor={p.venda.endereco} />
        <Dado rotulo="Situação na lista" valor={p.venda.kanban} />
        {p.linhas.map((l) => (
          <Texto key={l.venda} variante="legenda" tom="suave">
            {`${l.venda} · ${l.servico} · ${l.plano}`}
          </Texto>
        ))}
      </Secao>

      <Secao titulo="Cruzamento" icone="git-compare-outline">
        <Dado rotulo="ORDEM vinculada" valor={p.ordem || '—'} />
        <Dado rotulo="Método" valor={p.metodo} />
        <Dado rotulo="Motivo" valor={p.motivo} />
        <Dado rotulo="Observação" valor={p.obs} />
        <Dado rotulo="Endereço" valor={p.endereco ? `${p.endereco}${p.end_det ? ` — ${p.end_det}` : ''}` : ''} />
        {p.rejeitadas.length ? <Dado rotulo="ORDENS rejeitadas" valor={p.rejeitadas.join(', ')} /> : null}
        {p.ordem ? (
          <View className="flex-row gap-2">
            <Botao titulo="Confirmar" icone="checkmark-outline" tamanho="sm" style={{ flex: 1 }} desativado={ocupado || p.manual} onPress={() => fazer('confirmar', { ordem: p.ordem }, `Confirmar a ORDEM ${p.ordem}?`)} />
            <Botao titulo="Rejeitar" icone="close-outline" variante="perigo" tamanho="sm" style={{ flex: 1 }} desativado={ocupado} onPress={() => fazer('rejeitar', { ordem: p.ordem }, `Rejeitar a ORDEM ${p.ordem} para esta venda?`)} />
          </View>
        ) : null}
        {p.manual || p.rejeitadas.length ? (
          <Botao titulo="Desfazer ajustes desta venda" icone="arrow-undo-outline" variante="secundario" tamanho="sm" desativado={ocupado} onPress={() => fazer('desfazer', {}, 'Desfazer os ajustes desta venda?')} />
        ) : null}
      </Secao>

      {Object.keys(p.analitico).length ? (
        <Secao titulo={`Esteira da ORDEM ${p.ordem}`} icone="document-text-outline">
          {Object.entries(p.analitico).map(([k, v]) => (
            <Dado key={k} rotulo={k} valor={v} />
          ))}
        </Secao>
      ) : null}

      <Secao titulo="Vincular outra ORDEM" icone="link-outline">
        <Campo rotulo="ORDEM" value={ordem} onChangeText={setOrdem} keyboardType="number-pad" placeholder="Nº da ORDEM da Esteira" />
        <Botao titulo="Vincular à mão" icone="link-outline" tamanho="sm" desativado={ocupado || !ordem.trim()} onPress={() => fazer('vincular', { ordem: ordem.trim() }, `Vincular a ORDEM ${ordem.trim()}?`)} />
      </Secao>

      <Secao titulo="Sugestões do motor" icone="bulb-outline" semCartao>
        {p.sugestoes.linhas.length && iOrdem >= 0 ? (
          p.sugestoes.linhas.map((l, i) => {
            const o = String(l[iOrdem] ?? '');
            return (
              <Cartao key={`${o}-${i}`} style={{ padding: 12, gap: 6 }}>
                <Texto variante="corpoForte">{`ORDEM ${o}`}</Texto>
                <Texto variante="legenda" tom="suave">
                  {p.sugestoes.colunas
                    .map((c, j) => (j === iOrdem ? '' : `${c}: ${l[j] === true ? 'sim' : l[j] === false ? 'não' : (l[j] ?? '')}`))
                    .filter(Boolean)
                    .join(' · ')}
                </Texto>
                <Botao titulo="Vincular esta" icone="link-outline" variante="secundario" tamanho="sm" desativado={ocupado || o === p.ordem} onPress={() => fazer('vincular', { ordem: o }, `Vincular a ORDEM ${o}?`)} />
              </Cartao>
            );
          })
        ) : (
          <Aviso texto="Nenhuma ORDEM da Esteira perto da data desta venda." />
        )}
      </Secao>

      <Secao titulo="Comentário" icone="create-outline">
        <Campo value={comentario} onChangeText={setComentario} multiline placeholder="Comentário do cruzamento" />
        <Botao titulo="Salvar comentário" icone="save-outline" tamanho="sm" variante="secundario" desativado={ocupado || comentario === p.comentario} onPress={() => fazer('comentar', { comentario })} />
      </Secao>
    </>
  );
}
