/**
 * Aprovação da escala dos grupos pela Diretoria (/ponto/escala/grupos/aprovacao/ da web): os pendentes com os horários
 * de cada semana e a carga exigida, aprovar um ou vários, recusar com motivo, e os últimos decididos.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Folha } from '@/components/modulos/ponto/folha';
import { Botao, Campo, Cartao, Chip, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAprovacaoEscala, useDecidirEscala } from '@/hooks/modulos/ponto-escala';
import { mensagemDoErro } from '@/services/api';
import type { GrupoParaAprovar } from '@/services/modulos/ponto-escala';
import { dataHora } from '@/utils/formatar';

const horas = (h: number) => `${h.toFixed(1).replace('.', ',').replace(',0', '')}h`;

export default function AprovacaoDaEscala() {
  const { data, isPending, isError, error, refetch, isRefetching } = useAprovacaoEscala();
  const decidir = useDecidirEscala();
  const [marcados, setMarcados] = useState<number[]>([]);
  const [recusando, setRecusando] = useState<GrupoParaAprovar | null>(null);
  const [motivo, setMotivo] = useState('');
  const pendentes = data?.pendentes ?? [];
  const escolhidos = marcados.filter((id) => pendentes.some((p) => p.id === id));

  function enviar(corpo: Parameters<typeof decidir.mutate>[0]) {
    decidir.mutate(corpo, {
      onSuccess: (r) => {
        setMarcados([]);
        setRecusando(null);
        setMotivo('');
        Alert.alert('Aprovação da escala', r.mensagem);
      },
      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
    });
  }

  return (
    <TelaModulo titulo="Aprovar escalas" subtitulo="Grupos aguardando a Diretoria" carregando={isPending} erro={isError && !data ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          {escolhidos.length ? (
            <Botao
              titulo={`Aprovar ${escolhidos.length} marcado${escolhidos.length === 1 ? '' : 's'}`}
              icone="checkmark-done-outline"
              carregando={decidir.isPending}
              onPress={() =>
                Alert.alert('Aprovar os marcados?', `${escolhidos.length} grupo(s) passam a valer como aprovados pela Diretoria.`, [
                  { text: 'Voltar', style: 'cancel' },
                  { text: 'Aprovar', onPress: () => enviar({ acao: 'aprovar_marcados', marcados: escolhidos }) },
                ])
              }
            />
          ) : pendentes.length > 1 ? (
            <Botao titulo="Marcar todos" icone="checkbox-outline" variante="fantasma" tamanho="sm" onPress={() => setMarcados(pendentes.map((p) => p.id))} />
          ) : null}
          {pendentes.map((g, i) => (
            <Entrada key={g.id} indice={i < 8 ? i : 0}>
              <CartaoAprovar g={g}>
                <View className="flex-row flex-wrap items-center gap-2">
                  <Chip rotulo="Marcar" ativo={escolhidos.includes(g.id)} onPress={() => setMarcados((m) => (m.includes(g.id) ? m.filter((x) => x !== g.id) : [...m, g.id]))} />
                  <View className="flex-1">
                    <Botao titulo="Aprovar" icone="checkmark-outline" tamanho="sm" desativado={decidir.isPending} onPress={() => enviar({ acao: 'aprovar', grupo: g.id })} />
                  </View>
                  <View className="flex-1">
                    <Botao titulo="Recusar" icone="close-outline" variante="perigo" tamanho="sm" desativado={decidir.isPending} onPress={() => setRecusando(g)} />
                  </View>
                </View>
              </CartaoAprovar>
            </Entrada>
          ))}
          {!pendentes.length ? <EstadoVazio icone="checkmark-done-outline" titulo="Nada para aprovar" texto="Quando uma loja montar ou mudar um grupo, ele aparece aqui." /> : null}
          {data.decididos.length ? (
            <View className="gap-3">
              <Texto variante="rotulo" tom="suave">
                Decididos
              </Texto>
              {data.decididos.map((g) => (
                <CartaoAprovar key={g.id} g={g}>
                  <Texto variante="legenda" style={{ color: g.aprovacao === 'APROVADA' ? estado.sucesso : estado.perigo }}>
                    {[g.aprovacao_nome, g.decidido_por, g.decidido_em ? dataHora(g.decidido_em) : null].filter(Boolean).join(' · ')}
                  </Texto>
                  {g.motivo ? <Texto variante="legenda" tom="suave">{`Motivo: ${g.motivo}`}</Texto> : null}
                </CartaoAprovar>
              ))}
            </View>
          ) : null}
        </>
      ) : null}
      <Folha aberta={!!recusando} titulo={recusando ? `Recusar "${recusando.nome}"` : 'Recusar'} aoFechar={() => setRecusando(null)}>
        <Campo rotulo="Motivo (vai para quem montou o grupo)" value={motivo} onChangeText={setMotivo} multiline maxLength={300} />
        <Botao titulo="Recusar a escala" variante="perigo" desativado={!motivo.trim()} carregando={decidir.isPending} onPress={() => recusando && enviar({ acao: 'recusar', grupo: recusando.id, motivo: motivo.trim() })} />
      </Folha>
    </TelaModulo>
  );
}

function CartaoAprovar({ g, children }: { g: GrupoParaAprovar; children: React.ReactNode }) {
  return (
    <Cartao style={{ padding: 14, gap: 10, borderLeftWidth: 5, borderLeftColor: g.cor }}>
      <View className="flex-row items-start gap-2">
        <View className="flex-1">
          <Texto variante="corpoForte">{g.nome}</Texto>
          <Texto variante="legenda" tom="fraco">
            {[g.loja, `${g.n_pessoas} pessoa${g.n_pessoas === 1 ? '' : 's'}`, g.montado_por ? `por ${g.montado_por}` : null].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        {g.exigida ? <Selo texto={`exige ${g.exigida}h${g.uf ? ` (${g.uf})` : ''}`} cor={g.erros_carga.length ? estado.perigo : estado.sucesso} /> : null}
      </View>
      {g.semanas.map((s) => (
        <View key={s.n} className="gap-1">
          <Texto variante="legenda" tom="suave">{`${g.semanas.length > 1 ? `Semana ${s.n} · ` : ''}${horas(s.horas)}`}</Texto>
          <Texto variante="legenda">{s.dias.map((d) => `${d.dia} ${d.texto}`).join('  ·  ')}</Texto>
        </View>
      ))}
      {g.erros_carga.map((e) => (
        <Texto key={e} variante="legenda" tom="perigo">
          {e}
        </Texto>
      ))}
      {children}
    </Cartao>
  );
}
