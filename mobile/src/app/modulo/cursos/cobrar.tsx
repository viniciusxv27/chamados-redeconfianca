import { useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { dataCurta } from '@/components/modulos/cursos/pecas';
import { confirmar, Marcavel, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { Botao, Cartao, EstadoVazio, Icone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCobranca, useCobrar } from '@/hooks/modulos/cursos';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { dataHora } from '@/utils/formatar';

/** Cobrança no WhatsApp das lojas (cursos/cobrar_whatsapp.html): prévia por loja, escolher e mandar. */
export default function CobrarCursos() {
  const params = useLocalSearchParams<{ curso?: string }>();
  const [curso, mudarCurso] = useState<number>(Number(params.curso) || 0);
  const setCurso = (c: number) => (mudarCurso(c), setMarcadas(null));
  const { data, isPending, error, refetch, isRefetching } = useCobranca(curso);
  const cobrar = useCobrar();
  const [escolhidas, setMarcadas] = useState<Set<number> | null>(null);
  const [aberta, setAberta] = useState<number | null>(null);
  const cores = useCores();

  // Como a web: já vem marcado quem tem grupo.
  const marcadas = useMemo(() => escolhidas ?? new Set((data?.lojas ?? []).filter((l) => l.tem_grupo).map((l) => l.setor.id)), [escolhidas, data]);

  const enviar = () => {
    const setores = [...marcadas];
    if (!setores.length) return Alert.alert('Cobrar', 'Marque ao menos uma loja.');
    confirmar('Cobrar no WhatsApp', `Mandar a mensagem para ${setores.length} grupo(s) de loja?`, 'Mandar', () =>
      cobrar.mutate({ curso: curso || undefined, setores }, { onSuccess: (r) => Alert.alert('Cobrança', r.mensagem), onError: (e) => Alert.alert('Não deu para cobrar', mensagemDoErro(e)) }),
    false);
  };

  return (
    <TelaModulo
      titulo="Cobrar no WhatsApp"
      subtitulo={data?.curso ? data.curso.titulo : 'Todos os cursos em aberto'}
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}>
      {data ? (
        <>
          <Pilulas
            opcoes={[{ valor: 0, rotulo: 'Todos em aberto' }, ...data.todos_cursos.map((c) => ({ valor: c.id, rotulo: c.titulo.length > 26 ? `${c.titulo.slice(0, 25)}…` : c.titulo }))]}
            valor={curso}
            aoMudar={setCurso}
          />
          {data.sem_canal.length ? (
            <Cartao style={{ padding: 16, gap: 6, borderColor: estado.perigo }}>
              <Texto variante="corpoForte">O WhatsApp não está configurado neste servidor</Texto>
              <Texto variante="legenda" tom="suave">
                {`Falta: ${data.sem_canal.join(', ')}. Nada será enviado.`}
              </Texto>
            </Cartao>
          ) : null}
          <Texto variante="legenda" tom="suave">
            {`Cobrança automática: ${data.automatica.ligada ? `ligada (${data.automatica.dias.join(', ') || 'nenhum dia'}, às ${data.automatica.hora ?? '—'})` : 'desligada'}. A mesma loja não recebe duas cobranças em 30 minutos.`}
          </Texto>
          {data.lojas.length === 0 ? (
            <EstadoVazio icone="checkmark-done-outline" titulo="Ninguém para cobrar" texto="Todos já mandaram o comprovante." />
          ) : (
            <View className="gap-3">
              {data.lojas.map((l) => (
                <Cartao key={l.setor.id} style={{ padding: 14, gap: 8 }}>
                  <Marcavel rotulo={l.setor.nome} marcado={marcadas.has(l.setor.id)} desativado={!l.tem_grupo} aoMudar={(v) => setMarcadas(() => {
                    const n = new Set(marcadas);
                    if (v) n.add(l.setor.id);
                    else n.delete(l.setor.id);
                    return n;
                  })}>
                    <View className="flex-row items-center gap-2">
                      <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                        {l.setor.nome}
                      </Texto>
                      {l.tem_grupo ? <Selo texto={`${l.pessoas} pessoa(s)`} cor={estado.alerta} /> : <Selo texto="Sem grupo" cor={cores.texto3} />}
                    </View>
                  </Marcavel>
                  <Botao titulo={aberta === l.setor.id ? 'Esconder mensagem' : 'Ver mensagem'} tamanho="sm" variante="fantasma" onPress={() => setAberta(aberta === l.setor.id ? null : l.setor.id)} />
                  {aberta === l.setor.id ? (
                    <Texto variante="legenda" tom="suave" selectable>
                      {l.texto}
                    </Texto>
                  ) : null}
                </Cartao>
              ))}
              {data.sem_loja ? (
                <Texto variante="legenda" tom="fraco">
                  {`${data.sem_loja} pessoa(s) sem loja ficam de fora da cobrança.`}
                </Texto>
              ) : null}
              <Botao titulo={`Mandar para ${marcadas.size} grupo(s)`} icone="logo-whatsapp" tamanho="lg" carregando={cobrar.isPending} desativado={!marcadas.size || data.sem_canal.length > 0} onPress={enviar} />
            </View>
          )}

          {data.historico.length ? (
            <View className="gap-3">
              <Texto variante="titulo3">Últimas cobranças</Texto>
              {data.historico.map((h) => (
                <Cartao key={h.id} style={{ padding: 14, gap: 4 }}>
                  <View className="flex-row items-center gap-2">
                    <Icone nome={h.enviado ? 'checkmark-circle' : h.enviado === false ? 'alert-circle' : 'time-outline'} tamanho={16} cor={h.enviado ? estado.sucesso : h.enviado === false ? estado.perigo : cores.texto3} />
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {h.setor ?? 'Loja'}
                    </Texto>
                    <Texto variante="legenda" tom="fraco">
                      {dataHora(h.em)}
                    </Texto>
                  </View>
                  <Texto variante="legenda" tom="suave">
                    {`${h.origem}${h.por ? ` · ${h.por}` : ''} · ${h.pessoas} pessoa(s) · ${h.cursos.join(', ')}`}
                  </Texto>
                  {h.detalhe && h.enviado === false ? (
                    <Texto variante="legenda" tom="perigo">
                      {h.detalhe}
                    </Texto>
                  ) : null}
                </Cartao>
              ))}
            </View>
          ) : null}
          {data.curso ? (
            <Texto variante="legenda" tom="fraco">
              {`Prazo do curso: ${dataCurta(data.curso.prazo ?? '')}`}
            </Texto>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
