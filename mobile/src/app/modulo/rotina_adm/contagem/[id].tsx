import { File, Paths } from 'expo-file-system';
import * as Haptics from 'expo-haptics';
import { useLocalSearchParams } from 'expo-router';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Leitor } from '@/components/modulos/rotina_adm/leitor';
import { avisarErro, BarraProgresso, dataHoraCurta, Faixa, ir, Mini, numero, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Botao, BotaoGradiente, Campo, Cartao, EstadoVazio, Icone, Pressionavel, Segmentado, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useContagem, useFinalizarContagem } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import { ErroApi } from '@/services/api';
import { type ContagemLVUT, type Leitura, type RespostaBip, rotinaAdm, type Totais } from '@/services/modulos/rotina_adm';

type Tom = 'ok' | 'info' | 'alerta' | 'erro';
const TONS: Record<RespostaBip['resultado'], Tom> = { contado: 'ok', sobra: 'info', repetido: 'alerta', serial: 'alerta', outra_categoria: 'alerta', vazio: 'alerta', fechada: 'erro' };
const COR_AVISO: Record<Tom, string> = { ok: estado.sucesso, info: estado.info, alerta: estado.alerta, erro: estado.perigo };

/** Bips que ainda não subiram ficam num arquivo do aparelho (sem rede, nada se perde; volta ao reabrir). */
function arquivoDaFila(id: number) {
  try {
    return new File(Paths.document, `rotina-adm-lvut-fila-${id}.json`);
  } catch {
    return null;
  }
}

function vibrar(tom: Tom) {
  const tipo = tom === 'ok' ? Haptics.NotificationFeedbackType.Success : tom === 'erro' ? Haptics.NotificationFeedbackType.Error : Haptics.NotificationFeedbackType.Warning;
  void Haptics.notificationAsync(tipo).catch(() => undefined);
}

/** Contagem LVUT por bipagem: lista do SAP congelada, cada bip gravado na hora no servidor (a mesma rota da web). */
export default function ContagemLvut() {
  const id = numero(useLocalSearchParams<{ id: string }>().id) ?? 0;
  const { data: c, isPending, isError, error, refetch, isRefetching } = useContagem(id);
  return (
    <TelaModulo
      titulo={c ? `Contagem LVUT · ${c.categoria_nome}` : 'Contagem LVUT'}
      subtitulo={c ? `${c.loja.nome} · centro ${c.centro} · carga do SAP de ${dataHoraCurta(c.carga_em) || '—'}` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {c ? c.aberta ? <EmAndamento c={c} aoFechada={() => void refetch()} /> : <Finalizada c={c} /> : null}
    </TelaModulo>
  );
}

function EmAndamento({ c, aoFechada }: { c: ContagemLVUT; aoFechada: () => void }) {
  const cores = useCores();
  const [leituras, setLeituras] = useState<Leitura[]>(c.leituras);
  const [totais, setTotais] = useState<Totais>(c.totais);
  const [aviso, setAviso] = useState<{ texto: string; tom: Tom }>({ texto: 'Pronto para bipar. Cada bip fica salvo na hora.', tom: 'info' });
  const [naFila, setNaFila] = useState(0);
  const [aba, setAba] = useState<'bips' | 'falta'>('bips');
  const [busca, setBusca] = useState('');
  const fila = useRef<string[]>([]);
  const enviando = useRef(false);
  const finalizar = useFinalizarContagem(c.id);

  // A contagem recarregada (puxar para atualizar, outro aparelho) manda na lista (ajuste no render, sem efeito).
  const [base, setBase] = useState(c);
  if (base !== c) {
    setBase(c);
    setLeituras(c.leituras);
    setTotais(c.totais);
  }

  function guardarFila() {
    setNaFila(fila.current.length);
    const arq = arquivoDaFila(c.id);
    if (!arq) return;
    try {
      if (fila.current.length) void arq.write(JSON.stringify(fila.current)).catch(() => undefined);
      else if (arq.exists) arq.delete();
    } catch {
      // sem arquivo: a fila fica só na memória
    }
  }

  function aplicar(r: { leitura?: Leitura; leituras?: Leitura[]; totais?: Totais }) {
    if (r.leituras) setLeituras(r.leituras);
    else if (r.leitura) {
      const nova = r.leitura;
      setLeituras((xs) => [nova, ...xs.filter((l) => l.id !== nova.id)]);
    }
    if (r.totais) setTotais(r.totais);
  }

  async function processar() {
    if (enviando.current) return;
    enviando.current = true;
    try {
      while (fila.current.length) {
        const codigo = fila.current[0];
        let r: RespostaBip;
        try {
          r = await rotinaAdm.bipar(c.id, codigo);
        } catch (e) {
          const semRede = e instanceof ErroApi && (e.semConexao || e.status >= 500 || e.status === 429);
          if (semRede) {
            setAviso({ texto: 'Sem conexão: o bip ficou guardado neste aparelho e sobe quando a rede voltar.', tom: 'alerta' });
            break;
          }
          fila.current.shift();
          guardarFila();
          setAviso({ texto: e instanceof ErroApi ? e.message : 'Não deu para gravar este bip.', tom: 'erro' });
          vibrar('erro');
          continue;
        }
        fila.current.shift();
        guardarFila();
        aplicar(r);
        const tom = TONS[r.resultado] ?? 'info';
        setAviso({ texto: r.mensagem, tom });
        vibrar(tom);
        if (r.resultado === 'fechada') {
          fila.current = [];
          guardarFila();
          aoFechada();
          break;
        }
      }
    } finally {
      enviando.current = false;
    }
  }

  function lido(codigo: string) {
    fila.current.push(codigo);
    guardarFila();
    void processar();
  }

  // Ao abrir: bips guardados de antes (sem rede, app fechado) sobem primeiro.
  useEffect(() => {
    const arq = arquivoDaFila(c.id);
    if (!arq || !arq.exists) return;
    arq
      .text()
      .then((t) => {
        const guardados = JSON.parse(t) as unknown;
        if (Array.isArray(guardados) && guardados.length) {
          fila.current = [...guardados.map(String), ...fila.current];
          guardarFila();
          void processar();
        }
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c.id]);

  // Com fila: tenta subir a cada 5 s. Sem fila: a cada 15 s lê os bips gravados (outro aparelho contando junto).
  const voltas = useRef(0);
  useEffect(() => {
    const timer = setInterval(() => {
      voltas.current += 1;
      if (fila.current.length) void processar();
      else if (!enviando.current && voltas.current % 3 === 0)
        void rotinaAdm
          .estado(c.id)
          .then((r) => {
            if (r.status !== 'ABERTA') aoFechada();
            else aplicar(r);
          })
          .catch(() => undefined);
    }, 5000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c.id]);

  function desfazer(l: Leitura) {
    Alert.alert('Desfazer este bip?', `${l.nome || 'Fora do SAP'} · ${l.codigo}`, [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: 'Desfazer',
        style: 'destructive',
        onPress: () =>
          void rotinaAdm
            .desfazer(c.id, l.id)
            .then((r) => {
              aplicar(r);
              setAviso({ texto: r.ok ? 'Bip desfeito.' : r.erro || 'Não deu para desfazer este bip.', tom: r.ok ? 'info' : 'erro' });
            })
            .catch((e) => avisarErro(e)),
      },
    ]);
  }

  function confirmarFim() {
    if (fila.current.length) {
      Alert.alert('Ainda há bips para subir', 'Espere a conexão voltar: os bips guardados neste aparelho precisam subir antes de finalizar.');
      return;
    }
    Alert.alert(
      'Finalizar a contagem?',
      `${totais.contados} de ${totais.esperado} item(ns) do SAP bipado(s): ${totais.faltando} faltando e ${totais.sobras} fora da lista.\n\nDepois de finalizada, a contagem não reabre. Divergências viram itens para resolver no Centro de Recuperação LVUT até o fim do ciclo.`,
      [
        { text: 'Continuar bipando', style: 'cancel' },
        {
          text: 'Finalizar',
          onPress: () =>
            finalizar.mutate(undefined, {
              onSuccess: (r) => {
                vibrar('ok');
                Alert.alert('Contagem finalizada', r.mensagem);
              },
              onError: (e) => avisarErro(e),
            }),
        },
      ],
    );
  }

  // "Ainda faltando": o que o SAP tem e ninguém bipou, agrupado por produto (como a web).
  const faltando = useMemo(() => {
    const lidos = new Set(leituras.filter((l) => l.resultado === 'CONTADO').map((l) => l.chave));
    const porMaterial: Record<string, number> = {};
    lidos.forEach((k) => {
      if (k.startsWith('Q:')) {
        const m = k.slice(2).split('#')[0];
        porMaterial[m] = (porMaterial[m] || 0) + 1;
      }
    });
    const grupos: Record<string, { nome: string; material: string; n: number; seriais: string[]; semSerial: number }> = {};
    for (const e of c.esperado) {
      const falta = e.t === 'q' ? Math.max((e.q ?? 0) - (porMaterial[e.m] || 0), 0) : lidos.has(`S:${e.c}`) ? 0 : 1;
      if (!falta) continue;
      const g = (grupos[e.m] ??= { nome: e.n, material: e.m, n: 0, seriais: [], semSerial: 0 });
      g.n += falta;
      if (e.t === 'q') g.semSerial += falta;
      else g.seriais.push(e.c);
    }
    const termo = busca.trim().toUpperCase();
    return Object.values(grupos)
      .filter((g) => !termo || `${g.nome} ${g.material}`.toUpperCase().includes(termo) || g.seriais.some((s) => s.includes(termo)))
      .sort((a, b) => b.n - a.n || a.nome.localeCompare(b.nome));
  }, [leituras, c.esperado, busca]);

  return (
    <>
      <Cartao style={{ padding: 16, gap: 12 }}>
        <View className="flex-row items-end gap-2">
          <Texto variante="display" style={{ fontVariant: ['tabular-nums'] }}>
            {String(totais.contados)}
          </Texto>
          <Texto variante="corpo" tom="suave" style={{ marginBottom: 6 }}>
            / {totais.esperado} contados
          </Texto>
          <View className="ml-auto">
            <Selo texto="Só sai finalizando" cor={estado.alerta} />
          </View>
        </View>
        <BarraProgresso valor={totais.pct} cor={estado.sucesso} altura={10} />
        <Mini
          itens={[
            { rotulo: 'faltando', valor: totais.faltando, cor: totais.faltando ? estado.alerta : undefined },
            { rotulo: 'fora da lista', valor: totais.sobras, cor: totais.sobras ? estado.info : undefined },
            { rotulo: 'do SAP bipado', valor: `${totais.pct}%` },
          ]}
        />
      </Cartao>

      <Leitor aoLer={lido} desativado={finalizar.isPending} />

      <View style={{ padding: 12, borderRadius: 12, backgroundColor: `${COR_AVISO[aviso.tom]}1A`, borderLeftWidth: 4, borderLeftColor: COR_AVISO[aviso.tom] }}>
        <Texto variante="corpoForte" style={{ color: COR_AVISO[aviso.tom] }} accessibilityLiveRegion="polite">
          {aviso.texto}
        </Texto>
      </View>
      {naFila ? <Faixa icone="cloud-offline-outline" cor={estado.alerta} texto={`${naFila} bip(s) guardado(s) neste aparelho, esperando a conexão para subir.`} /> : null}

      <Segmentado
        opcoes={[
          { valor: 'bips', rotulo: `Últimos bips (${leituras.length})` },
          { valor: 'falta', rotulo: `Ainda faltando (${totais.faltando})` },
        ]}
        valor={aba}
        aoMudar={setAba}
      />
      {aba === 'bips' ? (
        leituras.length ? (
          <Cartao style={{ paddingVertical: 4 }}>
            {leituras.slice(0, 40).map((l, i) => (
              <View key={l.id} className="flex-row items-center gap-3" style={{ paddingHorizontal: 14, paddingVertical: 10, borderTopWidth: i ? 1 : 0, borderTopColor: cores.bordaSuave }}>
                <Selo texto={l.resultado === 'SOBRA' ? 'Fora da lista' : 'Contado'} cor={l.resultado === 'SOBRA' ? estado.info : estado.sucesso} />
                <View className="flex-1 gap-0.5">
                  <Texto variante="corpoForte" numberOfLines={1}>
                    {l.nome || 'Fora do SAP'}
                  </Texto>
                  <Texto variante="legenda" tom="suave" numberOfLines={1}>
                    {l.codigo} · {l.quando}
                    {l.quem ? ` · ${l.quem}` : ''}
                  </Texto>
                </View>
                <Pressionavel onPress={() => desfazer(l)} accessibilityRole="button" accessibilityLabel="Desfazer este bip" style={{ padding: 8 }}>
                  <Icone nome="arrow-undo-outline" tamanho={20} cor={cores.texto3} />
                </Pressionavel>
              </View>
            ))}
            {leituras.length > 40 ? (
              <Texto variante="legenda" tom="fraco" className="text-center" style={{ padding: 10 }}>
                … e mais {leituras.length - 40} bip(s) antes.
              </Texto>
            ) : null}
          </Cartao>
        ) : (
          <EstadoVazio icone="barcode-outline" titulo="Nenhum bip ainda" texto="Aponte a câmera para o serial/IMEI ou digite o código." />
        )
      ) : (
        <View className="gap-3">
          <Campo value={busca} onChangeText={setBusca} placeholder="Procurar produto ou serial" icone="search-outline" autoCapitalize="characters" autoCorrect={false} />
          {faltando.length ? (
            faltando.slice(0, 150).map((g) => <GrupoFalta key={g.material} g={g} />)
          ) : (
            <EstadoVazio icone="checkmark-done-outline" titulo={busca ? 'Nada com essa busca' : 'Tudo bipado!'} />
          )}
        </View>
      )}

      <Cartao style={{ padding: 16, gap: 12 }}>
        <TituloSecao titulo="Terminou de bipar tudo que tem na loja?" />
        <Texto variante="legenda" tom="suave">
          Ao finalizar, o que não foi bipado vira faltando e o que ficou fora da lista vira sobrando: cada item vai para o Centro de Recuperação LVUT.
        </Texto>
        <BotaoGradiente titulo="Finalizar contagem" icone="flag-outline" onPress={confirmarFim} carregando={finalizar.isPending} />
      </Cartao>
      <Texto variante="legenda" tom="fraco" className="text-center">
        Começada por {c.iniciada_por || '—'} em {dataHoraCurta(c.iniciada_em)}. Sair desta tela não cancela: a contagem continua aberta até finalizar.
      </Texto>
      <Botao titulo="Centro de Recuperação LVUT" icone="sync-outline" variante="fantasma" onPress={() => ir('/modulo/rotina_adm/recuperacao', { loja: c.loja.id })} />
    </>
  );
}

function GrupoFalta({ g }: { g: { nome: string; material: string; n: number; seriais: string[]; semSerial: number } }) {
  const cores = useCores();
  const [aberto, setAberto] = useState(false);
  return (
    <Cartao onPress={() => setAberto((v) => !v)} acessibilidade={`${g.n} faltando: ${g.nome}`} style={{ padding: 14, gap: 8 }}>
      <View className="flex-row items-center gap-3">
        <Texto variante="titulo3" style={{ color: estado.alerta, minWidth: 28, fontVariant: ['tabular-nums'] }}>
          {String(g.n)}
        </Texto>
        <Texto variante="corpoForte" className="flex-1" numberOfLines={2}>
          {g.nome}
        </Texto>
        <Icone nome={aberto ? 'chevron-up' : 'chevron-down'} tamanho={18} cor={cores.texto3} />
      </View>
      {aberto ? (
        <View className="gap-1">
          {g.seriais.length ? (
            <Texto variante="legenda" tom="suave" selectable>
              {g.seriais.slice(0, 60).join('  ')}
              {g.seriais.length > 60 ? ' …' : ''}
            </Texto>
          ) : null}
          {g.semSerial ? (
            <Texto variante="legenda" tom="suave">
              {g.semSerial} sem serial: bipe o código {g.material}
            </Texto>
          ) : null}
        </View>
      ) : null}
    </Cartao>
  );
}

function Finalizada({ c }: { c: ContagemLVUT }) {
  const cores = useCores();
  const abertos = c.divergencias.filter((i) => !i.resolvida_em).length;
  return (
    <>
      <Cartao style={{ padding: 16, gap: 10 }}>
        <View className="flex-row items-center gap-2">
          <Selo texto={`Finalizada em ${dataHoraCurta(c.finalizada_em)}`} cor={estado.sucesso} />
        </View>
        {c.resultado?.observacao ? (
          <Texto variante="legenda" tom="suave">
            {c.resultado.observacao}
          </Texto>
        ) : null}
      </Cartao>
      {c.divergencias.length ? (
        <>
          <Cartao style={{ paddingVertical: 4 }}>
            {c.divergencias.map((i, n) => (
              <View key={i.id} className="flex-row items-center gap-3" style={{ paddingHorizontal: 14, paddingVertical: 10, borderTopWidth: n ? 1 : 0, borderTopColor: cores.bordaSuave }}>
                <Selo texto={i.tipo_nome} cor={i.tipo === 'FALTA' ? estado.alerta : estado.info} />
                <View className="flex-1 gap-0.5">
                  <Texto variante="corpoForte" numberOfLines={1}>
                    {i.nome || 'Fora do SAP'}
                  </Texto>
                  <Texto variante="legenda" tom="suave" numberOfLines={1}>
                    {i.codigo}
                  </Texto>
                </View>
                {i.resolvida_em ? <Selo texto={i.resolucao_nome} cor={estado.sucesso} /> : <Selo texto="Em aberto" cor={estado.perigo} />}
              </View>
            ))}
          </Cartao>
          {abertos ? <Botao titulo="Resolver no Centro de Recuperação" icone="sync-outline" onPress={() => ir('/modulo/rotina_adm/recuperacao', { loja: c.loja.id })} /> : null}
        </>
      ) : (
        <EstadoVazio icone="checkmark-circle-outline" titulo="Bateu tudo" texto="Nenhuma divergência nesta contagem." />
      )}
    </>
  );
}
