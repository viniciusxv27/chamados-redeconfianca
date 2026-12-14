import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert } from 'react-native';

import { AvisoErro, Folha } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import { ResumoVerificacao } from '@/components/modulos/vendas/d1';
import { dataCurta, irParaVenda } from '@/components/modulos/vendas/pecas';
import { Botao, Campo, Cartao, EstadoVazio, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useContestarD1, useMinhasD1 } from '@/hooks/modulos/vendas_gestao';
import { mensagemDoErro } from '@/services/api';
import type { MinhaD1 } from '@/services/modulos/vendas_gestao';
import { reais } from '@/utils/dinheiro';

/** /vendas/d1/minhas/: as vendas da pessoa que a auditoria conferiu, com o botão de contestar a correção. */
export default function MinhasD1() {
  const { venda } = useLocalSearchParams<{ venda?: string }>();
  const q = useMinhasD1(venda);
  const contestar = useContestarD1();
  const [alvo, setAlvo] = useState<MinhaD1 | null>(null);
  const [texto, setTexto] = useState('');
  const d = q.data;

  return (
    <TelaModulo
      titulo="Conferência das minhas vendas"
      subtitulo={d ? (d.divergentes ? `${d.divergentes} ${d.divergentes === 1 ? 'venda corrigida' : 'vendas corrigidas'} pela auditoria` : 'Nenhuma venda corrigida') : undefined}
      carregando={q.isPending}
      erro={q.isError && !d ? q.error : undefined}
      aoAtualizar={() => void q.refetch()}
      atualizando={q.isRefetching}>
      {d && !d.linhas.length ? <EstadoVazio icone="checkmark-done-outline" titulo="Nada conferido ainda" texto="Quando a auditoria D-1 conferir uma venda sua, ela aparece aqui." /> : null}
      {d?.linhas.map((l) => (
        <Cartao key={l.id} style={{ padding: 16, gap: 10, borderWidth: l.destaque ? 2 : 1, ...(l.destaque ? { borderColor: marca[500] } : {}) }}>
          <Pressionavel onPress={() => irParaVenda(l.venda.id)} accessibilityLabel={`Abrir venda ${l.venda.id}`} style={{ gap: 4 }}>
            <Texto variante="corpoForte">{`#${l.venda.id} · ${l.venda.cliente}`}</Texto>
            <Texto variante="legenda" tom="fraco">
              {[dataCurta(l.venda.data), l.venda.loja, reais(l.venda.total)].filter(Boolean).join(' · ')}
            </Texto>
          </Pressionavel>
          <Selo texto={l.status === 'CONFORME' ? 'Conforme' : l.revertida ? 'Correção desfeita' : 'Divergente'} cor={l.status === 'CONFORME' || l.revertida ? estado.sucesso : estado.perigo} />
          <ResumoVerificacao ver={l} semTitulo />
          {l.pode_contestar ? (
            <Botao
              titulo="Contestar"
              variante="secundario"
              tamanho="sm"
              icone="chatbox-ellipses-outline"
              onPress={() => {
                contestar.reset();
                setTexto('');
                setAlvo(l);
              }}
            />
          ) : null}
        </Cartao>
      ))}
      <Folha
        aberta={!!alvo}
        aoFechar={() => setAlvo(null)}
        titulo="Contestar a correção"
        subtitulo={alvo ? `Venda #${alvo.venda.id}` : undefined}
        acao={{
          titulo: 'Enviar contestação',
          carregando: contestar.isPending,
          desativado: texto.trim().length < 10,
          onPress: () =>
            alvo &&
            contestar.mutate(
              { verificacao: alvo.id, texto: texto.trim() },
              {
                onSuccess: (r) => {
                  setAlvo(null);
                  Alert.alert('Pronto', r.mensagem);
                },
              },
            ),
        }}>
        <Campo rotulo="Por que a correção está errada?" ajuda="Pelo menos 10 letras." value={texto} onChangeText={setTexto} multiline />
        <AvisoErro mensagem={contestar.isError ? mensagemDoErro(contestar.error) : null} />
      </Folha>
    </TelaModulo>
  );
}
