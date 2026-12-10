/**
 * Grupos de escala por loja (/ponto/escala/grupos/ da web, 09–10/12/2026): cartões por loja com a carga da semana,
 * os 7 dias (ou as semanas do revezamento, até 4), as pessoas ("mudou de loja"), a cor e o checklist
 * (horários, pessoas, Sólides). Copiar para lojas é aqui (sem as pessoas). Criar/editar o grupo, importar da
 * Sólides e gravar na Sólides abrem a página do portal (é lá que a Sólides é chamada).
 */
import { useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Folha } from '@/components/modulos/ponto/folha';
import { SeletorTexto } from '@/components/modulos/ponto/gestao';
import { Botao, Cartao, Chip, Entrada, EstadoVazio, Icone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCopiarGrupo, useGruposEscala } from '@/hooks/modulos/ponto-escala';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { DiaCurto, GrupoEscala } from '@/services/modulos/ponto-escala';
import { abrirNoPortal } from '@/utils/links';

function horas(h: number) {
  return `${h.toFixed(1).replace('.', ',').replace(',0', '')}h`;
}

export default function GruposDeEscala() {
  const [loja, setLoja] = useState('');
  const { data, isPending, isError, error, refetch, isRefetching } = useGruposEscala(loja);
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

  const opcoesLoja = data ? [...(data.na_rede ? [{ valor: 'moldes', nome: 'Moldes da Sólides (sem loja)' }] : []), ...data.lojas.map((l) => ({ valor: String(l.id), nome: l.nome }))] : [];
  return (
    <TelaModulo titulo="Grupos de escala" subtitulo="Os horários de cada loja e quem segue cada um" carregando={isPending} erro={isError && !data ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <SeletorTexto rotulo="Loja" opcoes={opcoesLoja} valor={loja} aoEscolher={setLoja} todos="Todas as lojas" />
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
            </Cartao>
          ) : null}
          {data.pode_criar ? <Botao titulo="Novo grupo (no portal)" icone="add-circle-outline" variante="secundario" onPress={() => void abrirNoPortal(data.url_novo, 'Novo grupo de escala')} /> : null}
          {data.na_rede ? (
            <Botao titulo="Importar da Sólides e ligar pessoas (no portal)" icone="cloud-download-outline" variante="fantasma" tamanho="sm" onPress={() => void abrirNoPortal('/ponto/escala/grupos/?importar=1', 'Grupos de escala')} />
          ) : null}
          {data.grupos.length ? (
            data.grupos.map((g, i) => (
              <Entrada key={g.id} indice={i < 8 ? i : 0}>
                <CartaoGrupo
                  g={g}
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

function CartaoGrupo({ g, aoEditar, aoCopiar }: { g: GrupoEscala; aoEditar: () => void; aoCopiar?: () => void }) {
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
      <View className="flex-row gap-2">
        <View className="flex-1">
          <Botao titulo={g.pode_editar ? 'Editar no portal' : 'Ver no portal'} icone="open-outline" variante="secundario" tamanho="sm" onPress={aoEditar} />
        </View>
        {aoCopiar ? (
          <View className="flex-1">
            <Botao titulo="Copiar para lojas" icone="copy-outline" variante="fantasma" tamanho="sm" onPress={aoCopiar} />
          </View>
        ) : null}
      </View>
    </Cartao>
  );
}
