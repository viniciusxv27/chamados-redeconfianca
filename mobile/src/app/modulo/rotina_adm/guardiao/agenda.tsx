import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { AvisoLojaExtra, CartaoAgenda, COR_COLUNA, FiltroGuardiao, lojaDoRegistro, useFiltroGuardiao } from '@/components/modulos/rotina_adm/guardiao';
import { avisarErro, detalheDoItem, Escolhas, Faixa, ir, LinhaCheck, Mini, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Botao, BotaoIcone, Campo, Cartao, EstadoVazio, Icone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useGuardiao, useMarcarItem, useMissaoAgenda } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import type { CartaoMissao, LinhaChecklist } from '@/services/modulos/rotina_adm';
import { abrirNoPortal } from '@/utils/links';

const ANTES: Record<CartaoMissao['status'], CartaoMissao['status'] | null> = { ATRIBUIDA: null, EM_ACAO: 'ATRIBUIDA', CUMPRIDA: 'EM_ACAO' };
const DEPOIS: Record<CartaoMissao['status'], CartaoMissao['status'] | null> = { ATRIBUIDA: 'EM_ACAO', EM_ACAO: 'CUMPRIDA', CUMPRIDA: null };

/** Missão Guardião · Agenda de Missões: o quadro do ciclo, missão manual e o check-list/Rotina de hoje. */
export default function GuardiaoAgenda() {
  const cores = useCores();
  const f = useFiltroGuardiao();
  const { data: g, isPending, isError, error, refetch, isRefetching } = useGuardiao(f.pessoa, f.mes, f.loja);
  const missao = useMissaoAgenda();
  const marcar = useMarcarItem();
  const [titulo, setTitulo] = useState('');
  const [origem, setOrigem] = useState('GERENTE');
  const [prazo, setPrazo] = useState('');
  const [local, setLocal] = useState<Record<number, boolean>>({});

  const base = () => ({ pessoa: g?.gestor ? g.pessoa.id : undefined, mes: g?.mes, loja: lojaDoRegistro(g) });
  const podeMexer = !!g && (g.proprio || g.gestor);

  function mover(c: CartaoMissao, status: CartaoMissao['status']) {
    if (!c.id) return;
    missao.mutate({ ...base(), acao: 'mover', missao: c.id, status }, { onError: (e) => avisarErro(e) });
  }

  function excluir(c: CartaoMissao) {
    if (!c.id) return;
    const id = c.id;
    Alert.alert('Excluir esta missão?', c.titulo, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Excluir', style: 'destructive', onPress: () => missao.mutate({ ...base(), acao: 'excluir', missao: id }, { onError: (e) => avisarErro(e) }) },
    ]);
  }

  function incluir() {
    missao.mutate(
      { ...base(), acao: 'nova', titulo: titulo.trim(), origem, prazo: prazo || g?.hoje },
      {
        onSuccess: () => {
          setTitulo('');
          setPrazo('');
        },
        onError: (e) => avisarErro(e),
      },
    );
  }

  function alternar(l: LinhaChecklist) {
    const feito = !l.feito;
    setLocal((x) => ({ ...x, [l.id]: feito }));
    marcar.mutate(
      { id: l.id, feito },
      {
        onError: (e) => avisarErro(e, 'Não deu para salvar'),
        onSettled: () =>
          setLocal((x) => {
            const resto = { ...x };
            delete resto[l.id];
            return resto;
          }),
      },
    );
  }

  const checklist = (g?.checklist_hoje ?? []).map((l) => (l.id in local ? { ...l, feito: local[l.id] } : l));
  const agendaPts = g?.pilares.flatMap((p) => p.missoes).find((m) => m.chave === 'agenda');

  return (
    <TelaModulo
      titulo="Agenda de Missões"
      subtitulo={g ? `Central de Comando do Guardião · ciclo ${g.ciclo}` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {g ? (
        <>
          <FiltroGuardiao guardioes={g.guardioes} pessoa={g.pessoa.id} aoPessoa={f.setPessoa} lojas={g.lojas} loja={g.loja?.id} aoLoja={f.setLoja} meses={g.meses} mes={g.mes} aoMes={f.setMes} />
          <AvisoLojaExtra g={g} />
          <Mini
            itens={[
              { rotulo: 'missões atribuídas', valor: g.cartoes.length },
              { rotulo: 'missões cumpridas', valor: g.concluidas, cor: estado.sucesso },
              { rotulo: 'progresso', valor: g.cartoes.length ? `${Math.round((g.concluidas * 100) / g.cartoes.length)}%` : '—' },
            ]}
          />

          {podeMexer ? (
            <Cartao style={{ padding: 16, gap: 12 }}>
              <Texto variante="corpoForte">Nova missão</Texto>
              <Campo value={titulo} onChangeText={setTitulo} placeholder="Ex.: Organização de acessórios" maxLength={200} />
              <Escolhas opcoes={g.origens} valor={origem} aoMudar={setOrigem} />
              <Campo value={prazo} onChangeText={setPrazo} rotulo="Prazo (AAAA-MM-DD)" placeholder={g.hoje} maxLength={10} keyboardType="numbers-and-punctuation" />
              <Botao titulo="Incluir" icone="add" desativado={!titulo.trim()} carregando={missao.isPending && missao.variables?.acao === 'nova'} onPress={incluir} />
            </Cartao>
          ) : null}

          {g.colunas.map((col) => {
            const cartoes = g.cartoes.filter((c) => c.status === col.status);
            return (
              <View key={col.status} className="gap-2">
                <TituloSecao
                  titulo={`${col.nome} (${cartoes.length})`}
                  direita={<View style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: COR_COLUNA[col.status] }} />}
                />
                {cartoes.length ? (
                  cartoes.map((c, i) => (
                    <CartaoAgenda
                      key={`${col.status}${i}`}
                      c={c}
                      g={g}
                      acoes={
                        c.manual && podeMexer ? (
                          <View className="flex-row items-center gap-2">
                            {ANTES[c.status] ? <BotaoIcone icone="chevron-back" rotulo="Voltar" onPress={() => mover(c, ANTES[c.status] as CartaoMissao['status'])} /> : null}
                            <BotaoIcone icone="trash-outline" rotulo="Excluir" onPress={() => excluir(c)} />
                            <View className="flex-1" />
                            {DEPOIS[c.status] ? (
                              <Botao titulo="Avançar" icone="chevron-forward" tamanho="sm" variante="secundario" onPress={() => mover(c, DEPOIS[c.status] as CartaoMissao['status'])} />
                            ) : (
                              <Icone nome="checkmark-circle" tamanho={22} cor={estado.sucesso} />
                            )}
                          </View>
                        ) : undefined
                      }
                    />
                  ))
                ) : (
                  <Texto variante="legenda" tom="fraco">
                    Nada aqui.
                  </Texto>
                )}
              </View>
            );
          })}

          <Faixa
            icone="information-circle-outline"
            texto={
              g.regras_novas
                ? `A nota da Gestão da Agenda Semanal (${agendaPts?.pontos_txt ?? '0'}/${agendaPts?.maximo ?? 10}) vem do check-list diário da loja, da Rotina ADM e das demandas que outra pessoa atribuiu ao Guardião, cumpridas até o prazo. A missão que o próprio Guardião inclui organiza o dia, mas não soma pontos.`
                : `A nota da Gestão da Agenda Semanal (${agendaPts?.pontos_txt ?? '0'}/${agendaPts?.maximo ?? 20}) vem do check-list diário da loja e da Rotina ADM. As missões incluídas à mão organizam o dia, mas não somavam pontos neste mês.`
            }
          />

          <View className="gap-2">
            <TituloSecao titulo={`Check-list de abertura · hoje${checklist.length ? ` (${checklist.filter((l) => l.feito).length} de ${checklist.length})` : ''}`} />
            {checklist.length ? (
              <Cartao style={{ paddingHorizontal: 16, paddingVertical: 4 }}>
                {checklist.map((l, i) => (
                  <View key={l.id} style={i ? { borderTopWidth: 1, borderTopColor: cores.bordaSuave } : undefined}>
                    <LinhaCheck
                      titulo={l.titulo}
                      feito={l.feito}
                      detalhe={detalheDoItem(l)}
                      atrasado={l.atrasado}
                      podeMarcar={g.pode_marcar}
                      carregando={marcar.isPending && marcar.variables?.id === l.id}
                      aoMarcar={() => alternar(l)}
                    />
                  </View>
                ))}
              </Cartao>
            ) : (
              <EstadoVazio icone="list-outline" titulo="A loja ainda não tem check-list montado" />
            )}
            {checklist.length && !g.pode_marcar ? (
              <Texto variante="legenda" tom="fraco">
                Só a loja de {g.pessoa.nome} marca este check-list.
              </Texto>
            ) : null}
            {!checklist.length && g.gestor && g.loja ? <Botao titulo="Montar o check-list" variante="secundario" onPress={() => ir('/modulo/rotina_adm/checklist-editar', { loja: g.loja?.id })} /> : null}
          </View>

          <View className="gap-2">
            <TituloSecao titulo="Rotina ADM · hoje" direita={<Texto variante="legenda" tom="marca" onPress={() => void abrirNoPortal('/rotina/', 'Minha Rotina')}>Abrir a rotina</Texto>} />
            {g.rotina_hoje.length ? (
              <Cartao style={{ paddingVertical: 4 }}>
                {g.rotina_hoje.map((a, i) => (
                  <View key={a.id} className="flex-row items-center gap-3" style={{ paddingHorizontal: 14, paddingVertical: 10, borderTopWidth: i ? 1 : 0, borderTopColor: cores.bordaSuave }}>
                    <Icone nome={a.feita ? 'checkmark-circle' : 'ellipse-outline'} tamanho={20} cor={a.feita ? estado.sucesso : cores.texto3} />
                    <Texto variante="corpo" className="flex-1">
                      {a.titulo}
                    </Texto>
                    <Texto variante="legenda" tom="suave">
                      {a.inicio}–{a.fim}
                    </Texto>
                  </View>
                ))}
              </Cartao>
            ) : (
              <Texto variante="legenda" tom="fraco">
                {g.tem_rotina ? 'Nenhuma atividade da Rotina ADM hoje.' : 'Sem Rotina ADM ativa.'}
              </Texto>
            )}
          </View>
        </>
      ) : null}
    </TelaModulo>
  );
}
