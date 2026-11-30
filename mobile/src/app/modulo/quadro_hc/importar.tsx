/**
 * Importar a planilha do Quadro de HC (a /quadro-hc/importar/ da web, só quem gerencia):
 * 1. arquivo (.xlsx/.csv) ou link do Google; 2. prévia por bloco/loja — nada gravado —, com a loja de cada
 * bloco escolhível e cada mudança marcável; 3. aplica só o marcado e mostra o resumo.
 * Regras: quadro_hc/importacao.py (ler_entrada, montar_previa, aplicar_importacao). Movimentação para
 * escritório vem desmarcada (mexe em acessos); campo vazio na planilha nunca apaga.
 */
import * as DocumentPicker from 'expo-document-picker';
import * as Haptics from 'expo-haptics';
import { router } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { Marcavel } from '@/components/modulos/quadro_hc/formulario';
import { BarraDetalhe, Botao, Campo, Cartao, Chip, Icone, Selo, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import { mensagemDoErro } from '@/services/api';
import { type ArquivoPlanilha, type BlocoPrevia, type Previa, quadroHC, type ResumoImportacao } from '@/services/modulos/quadro_hc';
import { useQueryClient } from '@tanstack/react-query';
import { chavesQuadroHC } from '@/hooks/modulos/quadro_hc';

type Grupo = 'campo' | 'obs' | 'mov' | 'vaga' | 'carteira';
const GRUPOS: { valor: Grupo; rotulo: string }[] = [
  { valor: 'campo', rotulo: 'Cadastro' },
  { valor: 'obs', rotulo: 'Observações' },
  { valor: 'mov', rotulo: 'Movimentações' },
  { valor: 'vaga', rotulo: 'Vagas' },
  { valor: 'carteira', rotulo: 'Carteiras' },
];

type Item = { chave: string; grupo: Grupo; bloco: number | null; padrao: boolean };

/** Todas as caixas da prévia, com o grupo e se nascem marcadas (como os checkboxes da web: importar.html:181-246). */
function itensDa(p: Previa): Item[] {
  const itens: Item[] = [];
  for (const c of p.carteiras) if (c.chave) itens.push({ chave: c.chave, grupo: 'carteira', bloco: null, padrao: true });
  for (const b of p.blocos) {
    for (const pe of b.pessoas) {
      for (const c of pe.campos) itens.push({ chave: c.chave, grupo: c.campo === 'observacao' ? 'obs' : 'campo', bloco: b.i, padrao: true });
      if (pe.mov) itens.push({ chave: pe.mov.chave, grupo: 'mov', bloco: b.i, padrao: pe.mov.marcado });
    }
    for (const v of b.vagas) if (v.chave) itens.push({ chave: v.chave, grupo: 'vaga', bloco: b.i, padrao: true });
  }
  return itens;
}

function sucesso() {
  if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
}

export default function ImportarHC() {
  const cliente = useQueryClient();
  const [link, setLink] = useState('');
  const [arquivo, setArquivo] = useState<ArquivoPlanilha | null>(null);
  const [previa, setPrevia] = useState<Previa | null>(null);
  const [marcados, setMarcados] = useState<Record<string, boolean>>({});
  const [escolhas, setEscolhas] = useState<Record<string, string>>({});
  const [resumo, setResumo] = useState<ResumoImportacao | null>(null);
  const [ocupado, setOcupado] = useState<'' | 'ler' | 'previa' | 'aplicar'>('');
  const [erro, setErro] = useState('');

  const itens = useMemo(() => (previa ? itensDa(previa) : []), [previa]);
  const total = itens.filter((i) => marcados[i.chave]).length;

  function receber(nova: Previa, anterior: Previa | null) {
    // Mantém o que a pessoa já marcou/desmarcou; item novo nasce como na web.
    const antigos = new Set(anterior ? itensDa(anterior).map((i) => i.chave) : []);
    const m: Record<string, boolean> = {};
    for (const i of itensDa(nova)) m[i.chave] = antigos.has(i.chave) ? Boolean(marcados[i.chave]) : i.padrao;
    setMarcados(m);
    setPrevia(nova);
  }

  async function escolherArquivo() {
    const r = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true, type: ['text/csv', 'text/comma-separated-values', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', '*/*'] });
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    setArquivo({ uri: a.uri, name: a.name, mimeType: a.mimeType });
    setLink('');
  }

  async function ler() {
    setErro('');
    setOcupado('ler');
    try {
      const nova = await quadroHC.lerPlanilha(arquivo ? { arquivo } : { link: link.trim() }, previa?.token);
      setEscolhas({});
      receber(nova, null);
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setOcupado('');
    }
  }

  async function escolherLoja(bloco: BlocoPrevia, valor: string) {
    if (!previa) return;
    const novas = { ...escolhas, [String(bloco.i)]: valor };
    setEscolhas(novas);
    setErro('');
    setOcupado('previa');
    try {
      receber(await quadroHC.previa(previa.token, novas), previa);
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setOcupado('');
    }
  }

  function confirmarAplicar() {
    if (!previa) return;
    Alert.alert(`Aplicar ${total} item(ns) marcado(s)?`, 'Grava no cadastro, no quadro e nas carteiras. Movimentações de loja viram pedido no Acess.', [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Aplicar', onPress: () => void aplicar() },
    ]);
  }

  async function aplicar() {
    if (!previa) return;
    setErro('');
    setOcupado('aplicar');
    try {
      const r = await quadroHC.aplicarImportacao(
        previa.token,
        escolhas,
        itens.filter((i) => marcados[i.chave]).map((i) => i.chave),
      );
      sucesso();
      setResumo(r);
      setPrevia(null);
      void cliente.invalidateQueries({ queryKey: chavesQuadroHC.tudo });
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setOcupado('');
    }
  }

  function descartar() {
    if (previa) void quadroHC.descartarImportacao(previa.token).catch(() => undefined);
    setPrevia(null);
    setArquivo(null);
    setLink('');
    setEscolhas({});
  }

  function marcarGrupo(grupo: Grupo, v: boolean) {
    const m = { ...marcados };
    for (const i of itens) if (i.grupo === grupo) m[i.chave] = v;
    setMarcados(m);
  }

  return (
    <Tela>
      <BarraDetalhe titulo="Importar planilha" />
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
          {erro ? (
            <Cartao style={{ padding: 12, borderLeftWidth: 4, borderLeftColor: estado.perigo }}>
              <Texto variante="legenda" tom="perigo">
                {erro}
              </Texto>
            </Cartao>
          ) : null}

          {resumo ? (
            <Resumo r={resumo} aoNovo={() => setResumo(null)} />
          ) : !previa ? (
            <>
              <Texto variante="legenda" tom="suave">
                A planilha do quadro (blocos com cabeçalho Cargo / Nome por loja). Nada é gravado agora: primeiro vem a prévia, e só o que você marcar é aplicado.
              </Texto>
              <Cartao style={{ padding: 16, gap: 12 }}>
                <Botao titulo={arquivo ? arquivo.name : 'Escolher arquivo (.xlsx ou .csv)'} variante="secundario" icone="document-attach-outline" onPress={() => void escolherArquivo()} />
                <Texto variante="legenda" tom="fraco" style={{ textAlign: 'center' }}>
                  ou
                </Texto>
                <Campo
                  rotulo="Link da planilha do Google"
                  placeholder="https://docs.google.com/spreadsheets/d/…"
                  value={link}
                  onChangeText={(v) => {
                    setLink(v);
                    if (v) setArquivo(null);
                  }}
                  autoCapitalize="none"
                  autoCorrect={false}
                  keyboardType="url"
                />
              </Cartao>
              <Botao titulo="Ler a planilha" icone="eye-outline" desativado={!arquivo && !link.trim()} carregando={ocupado === 'ler'} onPress={() => void ler()} />
            </>
          ) : (
            <>
              <Topo previa={previa} />
              <View className="gap-2">
                <Texto variante="rotulo" tom="suave">
                  Marcar por tipo
                </Texto>
                <View className="flex-row flex-wrap gap-2">
                  {GRUPOS.map((g) => {
                    const doGrupo = itens.filter((i) => i.grupo === g.valor);
                    if (!doGrupo.length) return null;
                    const todos = doGrupo.every((i) => marcados[i.chave]);
                    return <Chip key={g.valor} rotulo={`${g.rotulo} · ${doGrupo.filter((i) => marcados[i.chave]).length}/${doGrupo.length}`} ativo={todos} onPress={() => marcarGrupo(g.valor, !todos)} />;
                  })}
                </View>
              </View>

              {previa.carteiras.length ? (
                <Cartao style={{ padding: 16, gap: 8 }}>
                  <Texto variante="corpoForte">Carteiras</Texto>
                  {previa.carteiras.map((c) =>
                    c.chave ? (
                      <Marcavel key={c.chave} rotulo={`Carteira ${c.nome}`} marcado={Boolean(marcados[c.chave])} aoMudar={(v) => setMarcados({ ...marcados, [c.chave]: v })}>
                        <Texto variante="corpoForte">{`${c.nome}${c.existente ? '' : ' (nova)'}`}</Texto>
                        {c.mudar_coord ? <Texto variante="legenda">{`Coordenação: ${c.coord_antes || '—'} → ${c.coord_depois}`}</Texto> : null}
                        {c.entrar.length ? <Texto variante="legenda">{`Entram: ${c.entrar.map((e) => (e.de ? `${e.nome} (sai de ${e.de})` : e.nome)).join(', ')}`}</Texto> : null}
                        {c.fora.length ? <Texto variante="legenda" tom="fraco">{`Não estão na planilha (ficam): ${c.fora.join(', ')}`}</Texto> : null}
                      </Marcavel>
                    ) : (
                      <View key={`k${c.i}`} className="flex-row items-center gap-2 py-1">
                        <Icone nome="checkmark" tamanho={16} cor={estado.sucesso} />
                        <Texto variante="legenda" className="flex-1">{`${c.nome}: já igual`}</Texto>
                      </View>
                    ),
                  )}
                </Cartao>
              ) : null}

              {previa.blocos.map((b) => (
                <CartaoBloco key={b.i} bloco={b} previa={previa} marcados={marcados} aoMarcar={(chave, v) => setMarcados({ ...marcados, [chave]: v })} aoEscolher={(v) => void escolherLoja(b, v)} ocupado={ocupado === 'previa'} />
              ))}

              {previa.pendencias.length ? (
                <Cartao style={{ padding: 16, gap: 6 }}>
                  <Texto variante="corpoForte">{`Pendências (${previa.pendencias.length})`}</Texto>
                  {previa.pendencias.map((p, i) => (
                    <Texto key={i} variante="legenda">{`${p.onde} · linha ${p.n} · ${p.nome}: ${p.motivo}`}</Texto>
                  ))}
                </Cartao>
              ) : null}

              <Botao titulo={`Aplicar ${total} marcado(s)`} icone="checkmark" desativado={!total || ocupado === 'previa'} carregando={ocupado === 'aplicar'} onPress={confirmarAplicar} />
              <Botao titulo="Descartar e ler outra" variante="fantasma" icone="refresh" desativado={Boolean(ocupado)} onPress={descartar} />
            </>
          )}
        </ScrollView>
      </KeyboardAvoidingView>
    </Tela>
  );
}

function Topo({ previa }: { previa: Previa }) {
  const t = previa.totais;
  const linhas: [string, number | undefined][] = [
    ['Blocos', t.blocos],
    ['Pessoas casadas', t.casadas],
    ['Campos do cadastro', t.campos],
    ['Observações', t.observacoes],
    ['Movimentações', t.movimentacoes],
    ['Vagas', t.vagas],
    ['Carteiras', t.carteiras],
    ['Pendências', t.pendencias],
  ];
  return (
    <Cartao style={{ padding: 16, gap: 8 }}>
      <Texto variante="corpoForte">Prévia (nada gravado)</Texto>
      <Texto variante="legenda" tom="fraco" numberOfLines={2}>
        {previa.origem}
      </Texto>
      <View className="flex-row flex-wrap gap-1.5">
        {linhas.map(([r, n]) => (n ? <Selo key={r} texto={`${n} ${r.toLowerCase()}`} cor={r === 'Pendências' ? estado.alerta : marca[500]} ponto={false} /> : null))}
      </View>
    </Cartao>
  );
}

function CartaoBloco({
  bloco: b,
  previa,
  marcados,
  aoMarcar,
  aoEscolher,
  ocupado,
}: {
  bloco: BlocoPrevia;
  previa: Previa;
  marcados: Record<string, boolean>;
  aoMarcar: (chave: string, v: boolean) => void;
  aoEscolher: (v: string) => void;
  ocupado: boolean;
}) {
  // Seletor trabalha com número: -1 = automático, 0 = sem loja, senão o id do setor.
  const itensLoja = useMemo(() => {
    const parecidos = new Set(b.candidatos.map((s) => s.id));
    return [
      { id: -1, nome: b.auto ? `Automático: ${b.auto.nome}` : 'Automático (não casou)' },
      { id: 0, nome: '— Sem loja (só o cadastro) —' },
      ...b.candidatos.map((s) => ({ id: s.id, nome: s.nome, detalhe: 'Parecido' })),
      ...previa.setores.filter((s) => !parecidos.has(s.id)),
    ];
  }, [b.auto, b.candidatos, previa.setores]);
  const valor = b.escolha === '' ? -1 : Number(b.escolha);

  return (
    <Cartao style={{ padding: 16, gap: 10 }}>
      <View className="gap-1">
        <Texto variante="titulo3">{b.titulo}</Texto>
        <Texto variante="legenda" tom="suave">
          {[`${b.total_pessoas} pessoa(s)`, b.vagas.length ? `${b.vagas.length} vaga(s)` : '', b.carteira ? `carteira ${b.carteira}` : ''].filter(Boolean).join(' · ')}
        </Texto>
        <View className="flex-row flex-wrap gap-1.5">
          {b.setor ? <Selo texto={b.escolha ? 'Escolhida à mão' : `Casou: ${b.setor.nome}`} cor={b.escolha ? estado.info : estado.sucesso} ponto={false} /> : <Selo texto="Sem loja: só o cadastro" cor={estado.alerta} ponto={false} />}
        </View>
      </View>
      <Seletor rotulo="Loja ou setor do bloco" placeholder="Automático" itens={itensLoja} valor={valor} carregando={ocupado} aoEscolher={(id) => aoEscolher(id === -1 ? '' : String(id))} />

      {b.pessoas.map((p) => (
        <View key={p.n} className="gap-1 pt-1" style={{ borderTopWidth: 1, borderTopColor: 'rgba(127,127,127,0.15)', paddingTop: 10 }}>
          <Texto variante="corpoForte">{p.nome}</Texto>
          <Texto variante="legenda" tom="fraco">{`${p.cargo || 'sem cargo na planilha'} · linha ${p.n}`}</Texto>
          {p.casada ? (
            <Texto variante="legenda" tom="suave">{`${p.cadastro} (pelo ${p.como}) · ${p.cargo_cadastro || 'sem cargo'} · ${p.loja_cadastro}`}</Texto>
          ) : (
            <Texto variante="legenda" tom="perigo">
              {p.pendencia}
            </Texto>
          )}
          {p.campos.map((c) => (
            <Marcavel key={c.chave} rotulo={`${c.rotulo} de ${p.nome}`} marcado={Boolean(marcados[c.chave])} aoMudar={(v) => aoMarcar(c.chave, v)}>
              <Texto variante="legenda">{`${c.rotulo}: ${c.antes} → ${c.depois}`}</Texto>
            </Marcavel>
          ))}
          {p.mov ? (
            <Marcavel rotulo={`Movimentação de ${p.nome}`} marcado={Boolean(marcados[p.mov.chave])} aoMudar={(v) => aoMarcar(p.mov!.chave, v)}>
              <Texto variante="legenda" style={{ fontWeight: '700' }}>{`Movimentação hoje: ${p.mov.texto}`}</Texto>
              {!p.mov.marcado ? (
                <Texto variante="legenda" tom="fraco">
                  Escritório/departamento: vem desmarcada (mexe em acessos).
                </Texto>
              ) : null}
            </Marcavel>
          ) : null}
          {p.avisos.map((a, i) => (
            <View key={i} className="flex-row gap-1.5">
              <Icone nome="information-circle-outline" tamanho={14} cor={estado.alerta} />
              <Texto variante="legenda" tom="suave" className="flex-1">
                {a}
              </Texto>
            </View>
          ))}
        </View>
      ))}

      {b.vagas.length ? (
        <View className="gap-1" style={{ borderTopWidth: 1, borderTopColor: 'rgba(127,127,127,0.15)', paddingTop: 10 }}>
          <Texto variante="rotulo" tom="suave">
            Vagas em aberto na planilha
          </Texto>
          {b.vagas.map((v) =>
            v.chave ? (
              <Marcavel key={v.chave} rotulo={`Abrir vaga de ${v.cargo}`} marcado={Boolean(marcados[v.chave])} aoMudar={(x) => aoMarcar(v.chave, x)}>
                <Texto variante="legenda">{`Abrir vaga de ${v.cargo}${v.observacao ? ` (${v.observacao})` : ''} · linha ${v.n}`}</Texto>
              </Marcavel>
            ) : (
              <Texto key={`v${v.n}`} variante="legenda" tom="fraco">{`${v.cargo || v.cargo_planilha || '(sem cargo)'} — ${v.situacao}`}</Texto>
            ),
          )}
        </View>
      ) : null}

      {b.ausentes.length ? (
        <Texto variante="legenda" tom="suave">{`No quadro desta loja e fora da planilha (só aviso): ${b.ausentes.map((a) => a.nome).join('; ')}`}</Texto>
      ) : null}
      {b.sem_mudanca.length ? <Texto variante="legenda" tom="fraco">{`${b.sem_mudanca.length} pessoa(s) já iguais ao cadastro: ${b.sem_mudanca.join(' · ')}`}</Texto> : null}
    </Cartao>
  );
}

function Resumo({ r, aoNovo }: { r: ResumoImportacao; aoNovo: () => void }) {
  const numeros: [string, number][] = [
    ['Pessoas alteradas', r.pessoas],
    ['Campos do cadastro', r.campos],
    ['Observações', r.observacoes],
    ['Movimentações', r.movimentacoes],
    ['Vagas abertas', r.vagas],
    ['Carteiras', r.carteiras],
  ];
  return (
    <>
      <Cartao style={{ padding: 16, gap: 10, borderLeftWidth: 4, borderLeftColor: estado.sucesso }}>
        <Texto variante="titulo3">Importação aplicada</Texto>
        <Texto variante="legenda" tom="fraco" numberOfLines={2}>{`De ${r.origem}`}</Texto>
        <View className="flex-row flex-wrap gap-1.5">
          {numeros.map(([rot, n]) => (
            <Selo key={rot} texto={`${n} ${rot.toLowerCase()}`} cor={n ? estado.sucesso : '#6B7280'} ponto={false} />
          ))}
        </View>
        {r.nao_marcados ? <Texto variante="legenda" tom="suave">{`${r.nao_marcados} item(ns) ficaram desmarcados e não foram aplicados.`}</Texto> : null}
      </Cartao>
      {r.erros.length ? (
        <Cartao style={{ padding: 16, gap: 6 }}>
          <Texto variante="corpoForte">Não aplicado</Texto>
          {r.erros.map((e, i) => (
            <Texto key={i} variante="legenda" tom="perigo">
              {e}
            </Texto>
          ))}
        </Cartao>
      ) : null}
      {r.linhas.length ? (
        <Cartao style={{ padding: 16, gap: 6 }}>
          <Texto variante="corpoForte">{`O que foi gravado (${r.linhas.length})`}</Texto>
          {r.linhas.map((l, i) => (
            <Texto key={i} variante="legenda">
              {l}
            </Texto>
          ))}
        </Cartao>
      ) : null}
      {r.pendencias.length ? (
        <Cartao style={{ padding: 16, gap: 6 }}>
          <Texto variante="corpoForte">{`Pendências (${r.pendencias.length})`}</Texto>
          {r.pendencias.map((p, i) => (
            <Texto key={i} variante="legenda">{`${p.onde} · linha ${p.n} · ${p.nome}: ${p.motivo}`}</Texto>
          ))}
        </Cartao>
      ) : null}
      <Botao titulo="Voltar ao quadro" icone="arrow-back" onPress={() => router.back()} />
      <Botao titulo="Importar outra planilha" variante="fantasma" icone="refresh" onPress={aoNovo} />
    </>
  );
}
