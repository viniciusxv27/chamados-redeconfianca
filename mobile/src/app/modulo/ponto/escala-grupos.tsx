/**
 * Grupos de escala por loja (/ponto/escala/grupos/ da web): o calendário do mês com a semana de verdade de cada um,
 * as lojas sem escala, o que está fora da carga da loja, e os cartões por loja com a carga da semana,
 * os 7 dias (ou as semanas do revezamento, até 4), as pessoas ("mudou de loja"), a cor e o checklist
 * (horários, pessoas, Sólides). Copiar para lojas é aqui (sem as pessoas). Criar/editar o grupo, importar da
 * Sólides e gravar na Sólides abrem a página do portal (é lá que a Sólides é chamada).
 */
import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { CalendarioEscala } from '@/components/modulos/ponto/calendario-escala';
import { Folha } from '@/components/modulos/ponto/folha';
import { SeletorTexto } from '@/components/modulos/ponto/gestao';
import { Botao, Cartao, Chip, Entrada, EstadoVazio, Icone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCopiarGrupo, useGruposEscala, useLojaFechada, useMontarGrupos } from '@/hooks/modulos/ponto-escala';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { DiaCurto, GrupoEscala, LojasSemEscala } from '@/services/modulos/ponto-escala';
import { abrirNoPortal } from '@/utils/links';

function horas(h: number) {
  return `${h.toFixed(1).replace('.', ',').replace(',0', '')}h`;
}

export default function GruposDeEscala() {
  // /ponto/escala/grupos/?loja=<id> (avisos e links) abre direto na loja.
  const p = useLocalSearchParams<{ loja?: string }>();
  const [escolhida, setLoja] = useState(p.loja ?? '');
  const { data, isPending, isError, error, refetch, isRefetching } = useGruposEscala(escolhida);
  const montar = useMontarGrupos();
  const fechar = useLojaFechada();
  const copiar = useCopiarGrupo();
  const [copiando, setCopiando] = useState<GrupoEscala | null>(null);
  const [destinos, setDestinos] = useState<number[]>([]);

  function confirmarCopia() {
    if (!copiando || !destinos.length) return;
    copiar.mutate(
      { id: copiando.id, lojas: destinos },
      {
        onSuccess: (r) => {
          setCopiando(null);
          setDestinos([]);
          Alert.alert('Grupos de escala', r.mensagem);
        },
        onError: (e) => Alert.alert('Não deu para copiar', mensagemDoErro(e)),
      },
    );
  }

  const avisar = { onSuccess: (r: { mensagem: string }) => Alert.alert('Grupos de escala', r.mensagem), onError: (e: unknown) => Alert.alert('Não deu certo', mensagemDoErro(e)) };
  function confirmarMontar() {
    Alert.alert('Montar pela escala da semana?', 'Quem está sem grupo e já tem a semana montada entra em grupo. Grupo novo aguarda a aprovação da Diretoria e nada vai para a Sólides.', [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Montar', onPress: () => montar.mutate(loja, avisar) },
    ]);
  }
  function confirmarFechar(id: number, nome: string) {
    Alert.alert('Tirar da escala?', `${nome} deixa de aparecer na escala. O resto do portal não muda, e dá para voltar atrás.`, [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Tirar',
        style: 'destructive',
        onPress: () =>
          fechar.mutate({ id, fechar: true }, {
            ...avisar,
            onSuccess: (r) => {
              setLoja('');
              avisar.onSuccess(r);
            },
          }),
      },
    ]);
  }

  // Quem só tem uma loja já abre nela: o servidor diz qual.
  const loja = escolhida || data?.loja || '';
  const umaLoja = !!data?.so_meu || /^\d+$/.test(loja);
  const foraDaCarga = data?.grupos.filter((g) => !g.inativo && g.erros_carga?.length) ?? [];
  const opcoesLoja = data ? [...(data.na_rede ? [{ valor: 'moldes', nome: 'Moldes da Sólides (sem loja)' }] : []), ...data.lojas.map((l) => ({ valor: String(l.id), nome: l.nome }))] : [];
  return (
    <TelaModulo titulo="Grupos de escala" subtitulo="Os horários de cada loja e quem segue cada um" carregando={isPending} erro={isError && !data ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          {data.e_diretoria ? (
            <Botao titulo={data.n_para_aprovar ? `Aprovar escalas (${data.n_para_aprovar})` : 'Aprovar escalas'} icone="checkmark-done-outline" variante={data.n_para_aprovar ? 'primario' : 'secundario'} onPress={() => router.push('/modulo/ponto/escala-aprovacao')} />
          ) : null}
          {!data.so_meu && (opcoesLoja.length > 1 || escolhida) ? <SeletorTexto rotulo="Loja" opcoes={opcoesLoja} valor={loja} aoEscolher={setLoja} todos={data.lojas.length > 1 || data.na_rede ? 'Todas as lojas' : null} /> : null}
          {data.calendario?.length && data.hoje && data.desde ? (
            <CalendarioEscala
              grupos={data.calendario}
              feriados={data.feriados ?? []}
              hoje={data.hoje}
              desde={data.desde}
              umaLoja={umaLoja}
              aoAbrirLoja={(id) => setLoja(String(id))}
              aoAbrirSemana={data.pode_ver_semana && /^\d+$/.test(loja) ? (inicio) => router.push({ pathname: '/modulo/ponto/escala-equipe', params: { inicio, setor: loja } }) : undefined}
            />
          ) : null}
          {data.sem_escala?.sem.length ? <SemEscala s={data.sem_escala} aoAbrir={(id) => setLoja(String(id))} /> : null}
          {foraDaCarga.length ? (
            <Cartao style={{ padding: 14, gap: 6, borderLeftWidth: 4, borderLeftColor: estado.perigo }}>
              <Texto variante="corpoForte">{`${foraDaCarga.length} grupo(s) fora da carga da loja (ES 40h, RJ e SP 42h)`}</Texto>
              {foraDaCarga.slice(0, 12).map((g) => (
                <Texto key={g.id} variante="legenda" tom="suave">
                  {`${umaLoja ? '' : `${g.loja} · `}${g.nome}: ${g.erros_carga?.join('; ')}`}
                </Texto>
              ))}
              {foraDaCarga.length > 12 ? <Texto variante="legenda" tom="fraco">{`e mais ${foraDaCarga.length - 12}: escolha a loja para ver`}</Texto> : null}
            </Cartao>
          ) : null}
          <View className="flex-row flex-wrap gap-2">
            <Selo texto={`${data.placar.grupos} grupo(s)`} cor="#8B5CF6" />
            <Selo texto={`${data.placar.pessoas} pessoa(s)`} cor={estado.info} />
            {data.placar.cargas.length ? <Selo texto={`cargas: ${data.placar.cargas.map(horas).join(', ')}`} cor={estado.sucesso} ponto={false} /> : null}
            {data.placar.mudou ? <Selo texto={`${data.placar.mudou} mudou de loja`} cor={estado.alerta} /> : null}
          </View>
          {data.equipe ? (
            <Cartao style={{ padding: 14, gap: 6 }}>
              <Texto variante="corpoForte">{`${data.equipe.em_grupo} de ${data.equipe.total} da loja em grupo (${data.equipe.pct}%)`}</Texto>
              {data.equipe.n_faltam ? (
                <Texto variante="legenda" tom="suave">
                  {`Faltam: ${data.equipe.faltam.join(', ')}${data.equipe.n_faltam > data.equipe.faltam.length ? ` e mais ${data.equipe.n_faltam - data.equipe.faltam.length}` : ''}`}
                </Texto>
              ) : (
                <Texto variante="legenda" tom="sucesso">
                  Toda a equipe está em algum grupo.
                </Texto>
              )}
              {data.equipe.pode_montar ? <Botao titulo="Montar pela escala da semana" icone="construct-outline" variante="secundario" tamanho="sm" carregando={montar.isPending} onPress={confirmarMontar} /> : null}
            </Cartao>
          ) : null}
          {data.pode_criar ? <Botao titulo="Novo grupo (no portal)" icone="add-circle-outline" variante="secundario" onPress={() => void abrirNoPortal(data.url_novo, 'Novo grupo de escala')} /> : null}
          {data.na_rede ? (
            <Botao titulo="Importar da Sólides e ligar pessoas (no portal)" icone="cloud-download-outline" variante="fantasma" tamanho="sm" onPress={() => void abrirNoPortal('/ponto/escala/grupos/?importar=1', 'Grupos de escala')} />
          ) : null}
          {data.pode_fechar_loja && /^\d+$/.test(loja) && !data.grupos.some((g) => !g.inativo) ? (
            <Botao titulo="Esta loja não existe mais: tirar da escala" icone="trash-outline" variante="fantasma" tamanho="sm" carregando={fechar.isPending} onPress={() => confirmarFechar(Number(loja), data.lojas.find((l) => String(l.id) === loja)?.nome ?? 'A loja')} />
          ) : null}
          {data.fechadas?.length && !loja ? (
            <Cartao style={{ padding: 14, gap: 8 }}>
              <Texto variante="corpoForte">Lojas fora da escala</Texto>
              {data.fechadas.map((l) => (
                <View key={l.id} className="flex-row items-center gap-2">
                  <Texto variante="legenda" className="flex-1">
                    {l.nome}
                  </Texto>
                  <Botao titulo="Voltar" variante="secundario" tamanho="sm" desativado={fechar.isPending} onPress={() => fechar.mutate({ id: l.id, fechar: false }, avisar)} />
                </View>
              ))}
            </Cartao>
          ) : null}
          {data.grupos.length ? (
            data.grupos.map((g, i) => (
              <Entrada key={g.id} indice={i < 8 ? i : 0}>
                <CartaoGrupo
                  g={g}
                  soMeu={!!data.so_meu}
                  aoEditar={() => void abrirNoPortal(g.url_web, g.nome)}
                  aoCopiar={
                    g.pode_editar && data.lojas_copiar.length
                      ? () => {
                          setDestinos([]);
                          setCopiando(g);
                        }
                      : undefined
                  }
                />
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="albums-outline" titulo="Nenhum grupo" texto="Os grupos de escala das lojas que você vê aparecem aqui." />
          )}
        </>
      ) : null}

      <Folha aberta={!!copiando} titulo={copiando ? `Copiar "${copiando.nome}"` : 'Copiar'} aoFechar={() => setCopiando(null)}>
        <Texto variante="legenda" tom="suave">
          Vão os horários, as folgas e as opções, sem as pessoas. Loja que já tem um grupo com este nome fica como está.
        </Texto>
        <ScrollView style={{ maxHeight: 320 }} contentContainerStyle={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {(data?.lojas_copiar ?? [])
            .filter((l) => l.id !== copiando?.loja_id)
            .map((l) => (
              <Chip key={l.id} rotulo={l.nome} ativo={destinos.includes(l.id)} onPress={() => setDestinos((d) => (d.includes(l.id) ? d.filter((x) => x !== l.id) : [...d, l.id]))} />
            ))}
        </ScrollView>
        <Botao titulo={`Copiar para ${destinos.length} loja(s)`} icone="copy-outline" desativado={!destinos.length} carregando={copiar.isPending} onPress={confirmarCopia} />
      </Folha>
    </TelaModulo>
  );
}

function Dias({ dias }: { dias: DiaCurto[] }) {
  const cores = useCores();
  return (
    <View className="flex-row flex-wrap gap-x-3 gap-y-1">
      {dias.map((d) => (
        <Texto key={d.dia} variante="legenda" tom={d.folga ? 'fraco' : 'suave'}>
          <Texto variante="legenda" style={{ color: cores.texto }}>
            {d.dia}
          </Texto>{' '}
          {d.texto}
        </Texto>
      ))}
    </View>
  );
}

/** Lojas que ainda não têm nenhum grupo com horário; tocar abre a loja. */
function SemEscala({ s, aoAbrir }: { s: LojasSemEscala; aoAbrir: (id: number) => void }) {
  const [aberto, setAberto] = useState(false);
  return (
    <Cartao style={{ padding: 14, gap: 8, borderLeftWidth: 4, borderLeftColor: estado.alerta }}>
      <Texto variante="corpoForte">{`${s.sem.length} de ${s.total} lojas sem escala`}</Texto>
      <Texto variante="legenda" tom="suave">{`${s.com} com escala (${s.pct}%) · ${s.n_sem_grupo} sem grupo · ${s.n_sem_horario} com grupo sem horário`}</Texto>
      {aberto ? (
        <View className="flex-row flex-wrap gap-2">
          {s.sem.map((l) => (
            <Chip key={l.id} rotulo={`${l.nome} · ${l.equipe} pessoa${l.equipe === 1 ? '' : 's'}`} ativo={false} onPress={() => aoAbrir(l.id)} />
          ))}
        </View>
      ) : null}
      <Botao titulo={aberto ? 'Esconder' : 'Ver as lojas'} variante="fantasma" tamanho="sm" onPress={() => setAberto((a) => !a)} />
    </Cartao>
  );
}

const COR_APROVACAO = { PENDENTE: estado.alerta, APROVADA: estado.sucesso, RECUSADA: estado.perigo };

function CartaoGrupo({ g, soMeu, aoEditar, aoCopiar }: { g: GrupoEscala; soMeu: boolean; aoEditar: () => void; aoCopiar?: () => void }) {
  return (
    <Cartao style={{ padding: 14, gap: 10, borderLeftWidth: 5, borderLeftColor: g.cor, opacity: g.inativo ? 0.6 : 1 }}>
      <View className="flex-row items-start gap-2">
        <View className="flex-1">
          <Texto variante="corpoForte">{g.nome}</Texto>
          <Texto variante="legenda" tom="fraco">
            {[g.loja ?? 'Molde (sem loja)', g.descricao, g.inativo ? 'inativo' : null].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        <Selo texto={`${horas(g.horas_semana)}/semana`} cor={g.cor} />
      </View>
      {g.aprovacao && !g.inativo ? (
        <View className="flex-row flex-wrap gap-2">
          <Selo texto={g.aprovacao_nome ?? g.aprovacao} cor={COR_APROVACAO[g.aprovacao]} />
          {g.exigida ? <Selo texto={`loja exige ${g.exigida}h`} cor={g.erros_carga?.length ? estado.perigo : estado.sucesso} ponto={false} /> : null}
        </View>
      ) : null}
      {g.aprovacao === 'RECUSADA' && g.aprovacao_motivo ? <Texto variante="legenda" tom="perigo">{`Recusado: ${g.aprovacao_motivo}`}</Texto> : null}
      {g.erros_carga?.map((e) => (
        <Texto key={e} variante="legenda" tom="perigo">
          {e}
        </Texto>
      ))}
      {g.semanas.length ? (
        g.semanas.map((s) => (
          <View key={s.n} className="gap-1">
            <Texto variante="legenda" tom="suave">{`Semana ${s.n} · ${horas(s.horas)}`}</Texto>
            <Dias dias={s.dias} />
          </View>
        ))
      ) : (
        <Dias dias={g.dias} />
      )}
      <View className="flex-row flex-wrap gap-2">
        {g.passos.map((p) => (
          <View key={p.rotulo} className="flex-row items-center gap-1">
            <Icone nome={p.ok ? 'checkmark-circle' : 'ellipse-outline'} tamanho={14} cor={p.ok ? estado.sucesso : estado.alerta} />
            <Texto variante="legenda" tom="suave">
              {p.rotulo}
            </Texto>
          </View>
        ))}
      </View>
      {g.pessoas.length ? (
        <Texto variante="legenda" tom="suave">
          {g.pessoas.map((p) => (p.mudou_de_loja ? `${p.nome} (mudou de loja)` : p.nome)).join(', ')}
        </Texto>
      ) : (
        <Texto variante="legenda" tom="fraco">
          Ninguém neste grupo ainda.
        </Texto>
      )}
      {soMeu ? null : (
        <View className="flex-row gap-2">
          <View className="flex-1">
            <Botao titulo={g.pode_editar || g.partes?.length ? 'Editar no portal' : 'Ver no portal'} icone="open-outline" variante="secundario" tamanho="sm" onPress={aoEditar} />
          </View>
          {aoCopiar ? (
            <View className="flex-1">
              <Botao titulo="Copiar para lojas" icone="copy-outline" variante="fantasma" tamanho="sm" onPress={aoCopiar} />
            </View>
          ) : null}
        </View>
      )}
    </Cartao>
  );
}
