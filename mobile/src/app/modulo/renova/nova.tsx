import { type Href, router } from 'expo-router';
import { type ComponentRef, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, KeyboardAvoidingView, Modal, Platform, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { CampoAssinatura } from '@/components/modulos/renova/assinatura';
import { FotoPedida, FotosAvaria } from '@/components/modulos/renova/fotos';
import { Aviso, COR_PADRAO, EscolhaItem, Marcar, ROXO_RENOVA, SimNao } from '@/components/modulos/renova/pecas';
import { Leitor } from '@/components/modulos/rotina_adm/leitor';
import { BarraDetalhe, Botao, Campo, Cartao, EsqueletoDetalhe, EstadoErro, Icone, Pressionavel, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, fontes } from '@/constants/theme';
import { useEnviarRenova, useFormularioRenova, usePreviaRenova } from '@/hooks/modulos/renova';
import { useCores } from '@/providers/tema';
import { ErroApi, mensagemDoErro } from '@/services/api';
import type { ArquivoLocal, FormularioRenova, ItemChecklist, Opcao, Previa } from '@/services/modulos/renova';
import { reais } from '@/utils/dinheiro';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const so = (t: string) => t.replace(/\D/g, '');

/** Mesmo dígito verificador do servidor (renova/validacao.py imei_valido): pega IMEI digitado errado antes de enviar. */
function imeiValido(imei: string) {
  if (!/^\d{15}$/.test(imei)) return false;
  let soma = 0;
  for (let i = 0; i < 15; i++) {
    let d = Number(imei[i]);
    if (i % 2 === 1) {
      d *= 2;
      if (d > 9) d -= 9;
    }
    soma += d;
  }
  return soma % 10 === 0;
}

type Estado = {
  aparelho_liga: string;
  modelo: string;
  armazenamento: string;
  cor: string;
  imei1: string;
  imei2: string;
  data_avaliacao: string;
  loja: number | null;
  saude_bateria: string;
  func: Record<string, string>;
  obsFunc: Record<string, string>;
  est: Record<string, string>;
  obsEst: Record<string, string>;
  observacoes: string;
  cliente_segue: string;
  vendedor_nome: string;
  vendedor_cpf: string;
  assinatura: string;
  data_responsavel: string;
  obrig: Record<string, boolean>;
  aparelho_novo: string;
  numero_venda: string;
  cliente_nome: string;
  cliente_cpf: string;
  contrato_cidade: string;
  assinatura_cliente: string;
};

function inicial(f: FormularioRenova): Estado {
  const loja = f.padroes.loja;
  return {
    aparelho_liga: '',
    modelo: '',
    armazenamento: '',
    cor: '',
    imei1: '',
    imei2: '',
    data_avaliacao: f.padroes.data_avaliacao,
    loja,
    saude_bateria: '',
    func: {},
    obsFunc: {},
    est: {},
    obsEst: {},
    observacoes: '',
    cliente_segue: '',
    vendedor_nome: f.padroes.vendedor_nome ?? '',
    vendedor_cpf: f.padroes.vendedor_cpf ?? '',
    assinatura: '',
    data_responsavel: f.padroes.data_responsavel,
    obrig: {},
    aparelho_novo: '',
    numero_venda: '',
    cliente_nome: '',
    cliente_cpf: '',
    contrato_cidade: loja ? (f.lojas_contrato[String(loja)]?.cidade ?? '') : '',
    assinatura_cliente: '',
  };
}

/** Erros da etapa, conferidos no app antes de seguir (o servidor confere tudo de novo no envio). */
function errosDaEtapa(etapa: number, e: Estado, f: FormularioRenova, fotos: Record<string, ArquivoLocal | null>): Record<string, string> {
  const x: Record<string, string> = {};
  if (etapa === 1) {
    if (e.aparelho_liga !== 'SIM') x.aparelho_liga = e.aparelho_liga === 'NAO' ? 'O portal não aceita aparelho que não liga.' : 'Diga se o aparelho liga.';
    if (!e.modelo) x.modelo = 'Escolha o modelo.';
    if (!e.armazenamento) x.armazenamento = 'Escolha o armazenamento.';
    if (!imeiValido(e.imei1)) x.imei1 = 'IMEI inválido: são 15 números (disque *#06# ou veja em Ajustes > Geral > Sobre).';
    if (e.imei2 && !imeiValido(e.imei2)) x.imei2 = 'IMEI 2 inválido: são 15 números.';
    else if (e.imei2 && e.imei2 === e.imei1) x.imei2 = 'O IMEI 2 está igual ao IMEI 1.';
    if (!e.loja) x.loja = 'Escolha a loja de origem.';
    const b = e.saude_bateria.replace('%', '').trim();
    if (!b) x.saude_bateria = 'Informe a saúde da bateria (Ajustes > Bateria > Saúde da bateria).';
    else if (!/^\d+$/.test(b) || Number(b) > 100) x.saude_bateria = 'Saúde da bateria vai de 0 a 100%.';
    if (!/^\d{4}-\d{2}-\d{2}$/.test(e.data_avaliacao)) x.data_avaliacao = 'Data no formato AAAA-MM-DD.';
    if (!fotos[f.foto_consulta.chave]) x.foto_consulta = 'Anexe o print da consulta do IMEI mostrando que o aparelho não tem restrição.';
  }
  if (etapa === 2) {
    const falta = f.funcionalidades.filter((i) => !e.func[i.chave]).map((i) => i.titulo);
    if (falta.length) x.funcionalidades = `Marque todas as funcionalidades: faltou ${falta.join(', ')}.`;
    const semNota = f.funcionalidades.filter((i) => e.func[i.chave] === 'OBS' && !(e.obsFunc[i.chave] ?? '').trim()).map((i) => i.titulo);
    if (semNota.length) x.obs_funcionalidades = `Descreva a observação: ${semNota.join(', ')}.`;
    if (e.func.liga_desliga === 'NAO') x.liga_desliga = 'Você marcou "Liga e desliga: não funciona" — o portal não aceita aparelho que não liga.';
  }
  if (etapa === 3) {
    const falta = f.estetica.filter((i) => !e.est[i.chave]).map((i) => i.titulo);
    if (falta.length) x.estetica = `Marque todos os itens da condição estética: faltou ${falta.join(', ')}.`;
    const semNota = f.estetica.filter((i) => e.est[i.chave] === 'OBS' && !(e.obsEst[i.chave] ?? '').trim()).map((i) => i.titulo);
    if (semNota.length) x.obs_estetica = `Descreva a observação: ${semNota.join(', ')}.`;
  }
  if (etapa === 4 && e.cliente_segue !== 'SIM') x.cliente_segue = 'A avaliação só é enviada quando o cliente quer seguir com a troca.';
  if (etapa === 5) {
    const falta = f.fotos.filter((p) => p.obrigatoria && !fotos[p.chave]).map((p) => p.titulo);
    if (falta.length) x.fotos = `Tire as fotos obrigatórias: ${falta.join(', ')}.`;
  }
  if (etapa === 6) {
    if (!e.vendedor_nome.trim()) x.vendedor_nome = 'Informe o nome do vendedor.';
    if (so(e.vendedor_cpf).length !== 11) x.vendedor_cpf = 'CPF do vendedor: são 11 números.';
    if (!e.assinatura) x.assinatura = 'Assine no quadro de assinatura.';
  }
  if (etapa === 7) {
    const falta = f.itens_obrigatorios.filter((i) => !e.obrig[i.chave]).map((i) => i.titulo);
    if (falta.length) x.itens_obrigatorios = `Confira todos os itens obrigatórios: ${falta.join('; ')}.`;
  }
  if (etapa === 8) {
    if (!e.aparelho_novo.trim()) x.aparelho_novo = 'Informe o aparelho novo que o cliente está levando.';
    if (!e.numero_venda.trim()) x.numero_venda = 'Informe o nº da venda no Vivo Go.';
    if (!e.cliente_nome.trim()) x.cliente_nome = 'Informe o nome completo do cliente.';
    if (so(e.cliente_cpf).length !== 11) x.cliente_cpf = 'CPF do cliente: são 11 números.';
    if (!e.contrato_cidade.trim()) x.contrato_cidade = 'Informe a cidade em que o contrato é assinado.';
    if (!e.assinatura_cliente) x.assinatura_cliente = 'O cliente precisa assinar o contrato no quadro.';
    if (f.sem_categoria) x.categoria = 'A categoria do chamado do Renova não está configurada. Peça ao SUPERADMIN para configurar antes de concluir.';
  }
  return x;
}

function Rotulo({ children }: { children: string }) {
  return (
    <Texto variante="rotulo" tom="fraco">
      {children}
    </Texto>
  );
}

function Erro({ texto }: { texto?: string }) {
  return texto ? (
    <Texto variante="legenda" tom="perigo">
      {texto}
    </Texto>
  ) : null;
}

/** Item do checklist com as três respostas, a ajuda do passo a passo e o campo de observação. */
function ItemComResposta({
  item,
  opcoes,
  valor,
  nota,
  maximo,
  aoMudar,
  aoMudarNota,
  ajuda,
}: {
  item: ItemChecklist;
  opcoes: Opcao[];
  valor: string;
  nota: string;
  maximo: number;
  aoMudar: (v: string) => void;
  aoMudarNota: (v: string) => void;
  ajuda: (chaves: string[]) => void;
}) {
  const cores = useCores();
  return (
    <Cartao style={{ padding: 14, gap: 10 }}>
      <View className="flex-row items-start gap-2">
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte">{item.titulo}</Texto>
          <Texto variante="legenda" tom="suave">
            {item.descricao}
          </Texto>
        </View>
        {item.passos.length ? (
          <Pressionavel onPress={() => ajuda(item.passos)} accessibilityRole="button" accessibilityLabel={`Como avaliar: ${item.titulo}`} style={{ padding: 4 }}>
            <Icone nome="help-circle-outline" tamanho={22} cor={cores.texto3} />
          </Pressionavel>
        ) : null}
      </View>
      <EscolhaItem opcoes={opcoes} valor={valor} aoMudar={aoMudar} />
      {valor === 'OBS' || valor === 'NAO' ? (
        <Campo
          value={nota}
          onChangeText={aoMudarNota}
          placeholder={valor === 'OBS' ? 'Descreva a observação (obrigatório)' : 'O que houve? (opcional)'}
          multiline
          maxLength={maximo}
        />
      ) : null}
    </Cartao>
  );
}

/** Nova avaliação do Vini Renova (a /renova/nova/ da web) em 8 etapas, com fotos, leitor de IMEI e assinaturas. */
export default function NovaRenova() {
  const { data: f, isPending, error, refetch } = useFormularioRenova();
  if (isPending || !f) {
    return (
      <Tela>
        <BarraDetalhe titulo="Nova avaliação" />
        <View style={{ padding: 20 }}>{error ? <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} /> : <EsqueletoDetalhe />}</View>
      </Tela>
    );
  }
  return <Formulario f={f} />;
}

function Formulario({ f }: { f: FormularioRenova }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const rolagem = useRef<ComponentRef<typeof ScrollView>>(null);
  const [etapa, setEtapa] = useState(1);
  const [e, setE] = useState<Estado>(() => inicial(f));
  const [fotos, setFotos] = useState<Record<string, ArquivoLocal | null>>({});
  const [avarias, setAvarias] = useState<ArquivoLocal[]>([]);
  const [erros, setErros] = useState<Record<string, string>>({});
  const [leitor, setLeitor] = useState<'imei1' | 'imei2' | null>(null);
  const [previa, setPrevia] = useState<Previa | null>(null);
  const calcular = usePreviaRenova();
  const enviar = useEnviarRenova();

  const mudar = <K extends keyof Estado>(k: K, v: Estado[K]) => {
    setE((atual) => ({ ...atual, [k]: v }));
    if (erros[k as string]) setErros(({ [k as string]: _, ...resto }) => resto);
  };
  const armazenamentos = useMemo(() => f.precos.filter((p) => p.modelo === e.modelo).map((p) => p.armazenamento), [f.precos, e.modelo]);
  const setores = useMemo(() => [...f.lojas, ...f.outros_setores.map((s) => ({ ...s, detalhe: 'Outro setor' }))], [f.lojas, f.outros_setores]);

  useEffect(() => {
    rolagem.current?.scrollTo({ y: 0, animated: false });
  }, [etapa]);

  // Etapa do valor: padrão e preço calculados no servidor (renova/padrao.py), como a tela da web mostra.
  useEffect(() => {
    if (etapa !== 4) return;
    calcular.mutate(
      { funcionalidades: e.func, estetica: e.est, saude_bateria: e.saude_bateria, modelo: e.modelo, armazenamento: e.armazenamento },
      { onSuccess: setPrevia, onError: () => setPrevia(null) },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [etapa]);

  const ajuda = (chaves: string[]) => {
    const passos = f.passos.filter((p) => chaves.includes(p.chave));
    if (!passos.length) return;
    Alert.alert(
      passos.map((p) => p.titulo).join(' · '),
      passos.map((p) => [...p.itens.map((i, n) => (p.numerado ? `${n + 1}. ${i}` : `• ${i}`)), ...(p.alerta ? [`⚠ ${p.alerta}`] : [])].join('\n')).join('\n\n'),
    );
  };

  const lido = (codigo: string) => {
    const digitos = so(codigo);
    if (digitos.length !== 15) {
      Alert.alert('Não é um IMEI', `Li "${codigo}". O IMEI tem 15 números — aponte para o código do IMEI na caixa ou digite.`);
      return;
    }
    if (leitor) mudar(leitor, digitos);
    setLeitor(null);
  };

  const seguir = () => {
    const x = errosDaEtapa(etapa, e, f, fotos);
    setErros(x);
    if (Object.keys(x).length) {
      rolagem.current?.scrollTo({ y: 0, animated: true });
      return;
    }
    if (etapa < 8) setEtapa(etapa + 1);
    else concluir();
  };

  const concluir = () => {
    const campos: Record<string, string> = {
      aparelho_liga: e.aparelho_liga,
      modelo: e.modelo,
      armazenamento: e.armazenamento,
      cor: e.cor.trim(),
      imei1: e.imei1,
      imei2: e.imei2,
      data_avaliacao: e.data_avaliacao,
      loja: e.loja ? String(e.loja) : '',
      saude_bateria: e.saude_bateria.replace('%', '').trim(),
      cliente_segue: e.cliente_segue,
      observacoes: e.observacoes.trim(),
      vendedor_nome: e.vendedor_nome.trim(),
      vendedor_cpf: e.vendedor_cpf,
      assinatura: e.assinatura,
      data_responsavel: e.data_responsavel,
      aparelho_novo: e.aparelho_novo.trim(),
      numero_venda: e.numero_venda.trim(),
      cliente_nome: e.cliente_nome.trim(),
      cliente_cpf: e.cliente_cpf,
      contrato_cidade: e.contrato_cidade.trim(),
      assinatura_cliente: e.assinatura_cliente,
    };
    f.funcionalidades.forEach((i) => {
      campos[`func_${i.chave}`] = e.func[i.chave] ?? '';
      if (e.obsFunc[i.chave]) campos[`obs_func_${i.chave}`] = e.obsFunc[i.chave];
    });
    f.estetica.forEach((i) => {
      campos[`est_${i.chave}`] = e.est[i.chave] ?? '';
      if (e.obsEst[i.chave]) campos[`obs_est_${i.chave}`] = e.obsEst[i.chave];
    });
    f.itens_obrigatorios.forEach((i) => {
      if (e.obrig[i.chave]) campos[`obrig_${i.chave}`] = 'on';
    });
    enviar.mutate(
      { campos, fotos, avarias },
      {
        onSuccess: (r) =>
          Alert.alert(r.aviso ? 'Avaliação salva' : 'Avaliação enviada', r.aviso ?? r.mensagem, [
            { text: 'Imprimir etiqueta', onPress: () => void abrirNoPortal(r.etiqueta, `Etiqueta ${r.codigo}`).then(() => router.replace(`/modulo/renova/${r.id}` as Href)) },
            { text: 'Ver avaliação', onPress: () => router.replace(`/modulo/renova/${r.id}` as Href) },
          ]),
        onError: (erro) => {
          const campos = erro instanceof ErroApi ? erro.campos : {};
          if (Object.keys(campos).length) {
            setErros(campos);
            const primeira = Math.min(...Object.keys(campos).map((c) => f.etapa_do_erro[c] ?? 8));
            setEtapa(primeira);
            Alert.alert('Confira a avaliação', Object.values(campos).join('\n\n'));
          } else {
            Alert.alert('Não deu para enviar', mensagemDoErro(erro));
          }
        },
      },
    );
  };

  const titulo = f.etapas.find((x) => x.numero === etapa)?.titulo ?? '';
  const errosVisiveis = Object.entries(erros);

  return (
    <Tela>
      <BarraDetalhe titulo="Nova avaliação" />
      <View style={{ paddingHorizontal: 20, paddingBottom: 10, gap: 8 }}>
        <View className="flex-row gap-1">
          {f.etapas.map((x) => (
            <Pressionavel
              key={x.numero}
              onPress={() => (x.numero < etapa ? setEtapa(x.numero) : undefined)}
              accessibilityRole="button"
              accessibilityLabel={`Etapa ${x.numero}: ${x.titulo}`}
              style={{ flex: 1, height: 6, borderRadius: 3, backgroundColor: x.numero <= etapa ? ROXO_RENOVA : cores.borda }}>
              <View />
            </Pressionavel>
          ))}
        </View>
        <Texto variante="titulo3">{`${etapa}. ${titulo}`}</Texto>
      </View>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <ScrollView ref={rolagem} contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 40, gap: 14 }} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
          {errosVisiveis.length ? <Aviso texto={errosVisiveis.map(([, v]) => v).join('\n')} /> : null}

          {etapa === 1 ? (
            <>
              <Cartao style={{ padding: 14, gap: 10 }}>
                <Texto variante="corpoForte">O aparelho liga?</Texto>
                <SimNao valor={e.aparelho_liga} aoMudar={(v) => mudar('aparelho_liga', v)} />
                {e.aparelho_liga === 'NAO' ? <Aviso texto="Aparelho que não liga não entra na troca: a avaliação termina aqui." /> : null}
              </Cartao>
              {e.aparelho_liga !== 'NAO' ? (
                <>
                  <Seletor
                    rotulo="Modelo"
                    placeholder="Escolha o modelo"
                    itens={f.modelos.map((m, i) => ({ id: i + 1, nome: m }))}
                    valor={e.modelo ? f.modelos.indexOf(e.modelo) + 1 || null : null}
                    aoEscolher={(id: number) => {
                      mudar('modelo', f.modelos[id - 1] ?? '');
                      mudar('armazenamento', '');
                    }}
                    erro={erros.modelo}
                  />
                  <View style={{ gap: 8 }}>
                    <Rotulo>Armazenamento</Rotulo>
                    {e.modelo ? (
                      <EscolhaItem opcoes={armazenamentos.map((a) => ({ valor: a, rotulo: a }))} valor={e.armazenamento} aoMudar={(v) => mudar('armazenamento', v)} />
                    ) : (
                      <Texto variante="legenda" tom="suave">
                        Escolha o modelo primeiro.
                      </Texto>
                    )}
                    <Erro texto={erros.armazenamento} />
                  </View>
                  <Campo rotulo="Cor" value={e.cor} onChangeText={(v) => mudar('cor', v)} maxLength={60} />
                  <View className="flex-row items-end gap-2">
                    <View className="flex-1">
                      <Campo rotulo="IMEI 1" value={e.imei1} onChangeText={(v) => mudar('imei1', so(v).slice(0, 15))} keyboardType="number-pad" maxLength={15} erro={erros.imei1} ajuda="Disque *#06# ou veja em Ajustes > Geral > Sobre." />
                    </View>
                    <Botao titulo="Ler" icone="barcode-outline" variante="secundario" onPress={() => setLeitor('imei1')} style={{ marginBottom: erros.imei1 ? 44 : 24 }} />
                  </View>
                  <View className="flex-row items-end gap-2">
                    <View className="flex-1">
                      <Campo rotulo="IMEI 2 (opcional)" value={e.imei2} onChangeText={(v) => mudar('imei2', so(v).slice(0, 15))} keyboardType="number-pad" maxLength={15} erro={erros.imei2} />
                    </View>
                    <Botao titulo="Ler" icone="barcode-outline" variante="secundario" onPress={() => setLeitor('imei2')} style={{ marginBottom: erros.imei2 ? 20 : 0 }} />
                  </View>
                  <Campo rotulo="Saúde da bateria (%)" value={e.saude_bateria} onChangeText={(v) => mudar('saude_bateria', so(v).slice(0, 3))} keyboardType="number-pad" erro={erros.saude_bateria} ajuda="Ajustes > Bateria > Saúde da bateria." />
                  <Seletor
                    rotulo="Loja (origem)"
                    placeholder="Escolha a loja"
                    itens={setores}
                    valor={e.loja}
                    aoEscolher={(id: number) => {
                      const cidadeAntes = e.loja ? (f.lojas_contrato[String(e.loja)]?.cidade ?? '') : '';
                      mudar('loja', id);
                      if (!e.contrato_cidade || e.contrato_cidade === cidadeAntes) mudar('contrato_cidade', f.lojas_contrato[String(id)]?.cidade ?? '');
                    }}
                    erro={erros.loja}
                  />
                  <Campo rotulo="Data da avaliação (AAAA-MM-DD)" value={e.data_avaliacao} onChangeText={(v) => mudar('data_avaliacao', v)} maxLength={10} erro={erros.data_avaliacao} />
                  <View style={{ gap: 8 }}>
                    <FotoPedida
                      titulo={f.foto_consulta.titulo}
                      descricao={f.foto_consulta.descricao}
                      obrigatoria
                      arquivo={fotos[f.foto_consulta.chave] ?? null}
                      aoMudar={(a) => setFotos((x) => ({ ...x, [f.foto_consulta.chave]: a }))}
                      erro={Boolean(erros.foto_consulta)}
                    />
                    <Botao
                      titulo="Abrir a consulta oficial do IMEI"
                      variante="fantasma"
                      icone="shield-checkmark-outline"
                      onPress={() => router.push(`/modulo/renova/consulta?url=${encodeURIComponent(f.consulta_imei_url)}` as Href)}
                    />
                  </View>
                </>
              ) : null}
            </>
          ) : null}

          {etapa === 2
            ? f.funcionalidades.map((i) => (
                <ItemComResposta
                  key={i.chave}
                  item={i}
                  opcoes={f.opcoes_funcionalidade}
                  valor={e.func[i.chave] ?? ''}
                  nota={e.obsFunc[i.chave] ?? ''}
                  maximo={f.observacao_item_max}
                  aoMudar={(v) => mudar('func', { ...e.func, [i.chave]: v })}
                  aoMudarNota={(v) => mudar('obsFunc', { ...e.obsFunc, [i.chave]: v })}
                  ajuda={ajuda}
                />
              ))
            : null}

          {etapa === 3 ? (
            <>
              {f.estetica.map((i) => (
                <ItemComResposta
                  key={i.chave}
                  item={i}
                  opcoes={f.opcoes_estetica}
                  valor={e.est[i.chave] ?? ''}
                  nota={e.obsEst[i.chave] ?? ''}
                  maximo={f.observacao_item_max}
                  aoMudar={(v) => mudar('est', { ...e.est, [i.chave]: v })}
                  aoMudarNota={(v) => mudar('obsEst', { ...e.obsEst, [i.chave]: v })}
                  ajuda={ajuda}
                />
              ))}
              <Campo rotulo="Observações gerais (opcional)" value={e.observacoes} onChangeText={(v) => mudar('observacoes', v)} multiline maxLength={4000} />
            </>
          ) : null}

          {etapa === 4 ? (
            <>
              <Cartao style={{ padding: 18, gap: 12 }}>
                {calcular.isPending ? (
                  <Texto variante="legenda" tom="suave">
                    Calculando o padrão…
                  </Texto>
                ) : previa ? (
                  <>
                    <View className="flex-row items-center gap-3">
                      <View style={{ width: 54, height: 54, borderRadius: 16, backgroundColor: comAlfa(COR_PADRAO[previa.padrao] ?? ROXO_RENOVA, 0.15), alignItems: 'center', justifyContent: 'center' }}>
                        <Texto variante="titulo1" style={{ color: COR_PADRAO[previa.padrao] ?? ROXO_RENOVA, fontFamily: fontes.extranegrito }}>
                          {previa.padrao}
                        </Texto>
                      </View>
                      <View className="flex-1">
                        <Texto variante="corpoForte">{`Padrão ${previa.padrao} · ${previa.padrao_nome ?? ''}`}</Texto>
                        <Texto variante="legenda" tom="suave">{`${e.modelo} ${e.armazenamento}`}</Texto>
                      </View>
                    </View>
                    <Texto variante="titulo1" style={{ color: ROXO_RENOVA }}>
                      {previa.na_tabela ? reais(previa.valor) : 'Fora da tabela'}
                    </Texto>
                    <Texto variante="legenda" tom="suave">
                      Valor estimado de troca. O padrão sai das avarias sinalizadas e da tabela — ninguém escolhe.
                    </Texto>
                    {previa.motivos.length ? (
                      <View style={{ gap: 4 }}>
                        {previa.motivos.map((m, i) => (
                          <Texto key={i} variante="legenda" style={{ color: COR_PADRAO[m.letra] ?? cores.texto2 }}>
                            {`${m.letra} · ${m.texto}`}
                          </Texto>
                        ))}
                      </View>
                    ) : (
                      <Texto variante="legenda" style={{ color: estado.sucesso }}>
                        Nenhuma avaria sinalizada.
                      </Texto>
                    )}
                    {!previa.na_tabela ? <Aviso texto="Esse modelo com esse armazenamento não está na tabela de avaliação — peça ao SUPERADMIN para incluir." /> : null}
                  </>
                ) : (
                  <Aviso texto="Não deu para calcular o padrão agora. Volte uma etapa e tente de novo." cor={estado.alerta} icone="warning-outline" />
                )}
              </Cartao>
              <Cartao style={{ padding: 14, gap: 10 }}>
                <Texto variante="corpoForte">O cliente quer seguir com a troca?</Texto>
                <SimNao valor={e.cliente_segue} aoMudar={(v) => mudar('cliente_segue', v)} rotuloSim="Sim, segue" rotuloNao="Não, desistiu" />
                {e.cliente_segue === 'NAO' ? (
                  <>
                    <Aviso texto="A avaliação só é enviada quando o cliente quer seguir com a troca. Nada foi gravado." cor={estado.alerta} icone="information-circle-outline" />
                    <Botao titulo="Encerrar sem enviar" variante="fantasma" onPress={() => router.back()} />
                  </>
                ) : null}
              </Cartao>
            </>
          ) : null}

          {etapa === 5 ? (
            <>
              {f.fotos.map((p) => (
                <FotoPedida
                  key={p.chave}
                  titulo={p.titulo}
                  descricao={p.descricao}
                  obrigatoria={p.obrigatoria}
                  arquivo={fotos[p.chave] ?? null}
                  aoMudar={(a) => setFotos((x) => ({ ...x, [p.chave]: a }))}
                  erro={Boolean(erros.fotos)}
                />
              ))}
              <FotosAvaria fotos={avarias} maximo={f.fotos_avaria_max} aoMudar={setAvarias} />
            </>
          ) : null}

          {etapa === 6 ? (
            <>
              <Campo rotulo="Nome do vendedor" value={e.vendedor_nome} onChangeText={(v) => mudar('vendedor_nome', v)} maxLength={150} erro={erros.vendedor_nome} />
              <Campo rotulo="CPF do vendedor" value={e.vendedor_cpf} onChangeText={(v) => mudar('vendedor_cpf', v)} keyboardType="number-pad" maxLength={14} erro={erros.vendedor_cpf} ajuda="Vai no contrato." />
              <CampoAssinatura rotulo="Assinatura do vendedor" quem="o vendedor" valor={e.assinatura} aoMudar={(v) => mudar('assinatura', v)} erro={erros.assinatura} />
            </>
          ) : null}

          {etapa === 7 ? (
            <Cartao style={{ padding: 14, gap: 4 }}>
              {f.itens_obrigatorios.map((i) => (
                <View key={i.chave} className="flex-row items-start gap-2">
                  <View className="flex-1">
                    <Marcar marcado={Boolean(e.obrig[i.chave])} titulo={i.titulo} texto={i.descricao} aoMudar={(v) => mudar('obrig', { ...e.obrig, [i.chave]: v })} />
                  </View>
                  {i.passos.length ? (
                    <Pressionavel onPress={() => ajuda(i.passos)} accessibilityRole="button" accessibilityLabel={`Como fazer: ${i.titulo}`} style={{ padding: 8 }}>
                      <Icone nome="help-circle-outline" tamanho={22} cor={cores.texto3} />
                    </Pressionavel>
                  ) : null}
                </View>
              ))}
            </Cartao>
          ) : null}

          {etapa === 8 ? (
            <>
              <Cartao style={{ padding: 14, gap: 6 }}>
                <Texto variante="corpoForte">Termo de transferência de propriedade</Texto>
                <Texto variante="legenda" tom="suave">
                  {`O cliente transfere a ${f.contrato_empresa} o aparelho ${e.modelo} ${e.armazenamento}${e.cor ? ` · ${e.cor}` : ''} (IMEI ${e.imei1}${e.imei2 ? ` / ${e.imei2}` : ''}), bateria ${e.saude_bateria || '—'}%. O contrato completo sai para imprimir depois do envio.`}
                </Texto>
              </Cartao>
              <Campo rotulo="Aparelho novo que o cliente leva" value={e.aparelho_novo} onChangeText={(v) => mudar('aparelho_novo', v)} maxLength={150} erro={erros.aparelho_novo} />
              <Campo rotulo="Nº da venda (Vivo Go)" value={e.numero_venda} onChangeText={(v) => mudar('numero_venda', v)} maxLength={f.numero_venda_max} autoCapitalize="characters" autoCorrect={false} erro={erros.numero_venda} />
              <Campo rotulo="Nome completo do cliente" value={e.cliente_nome} onChangeText={(v) => mudar('cliente_nome', v)} maxLength={150} autoCapitalize="words" erro={erros.cliente_nome} />
              <Campo rotulo="CPF do cliente" value={e.cliente_cpf} onChangeText={(v) => mudar('cliente_cpf', v)} keyboardType="number-pad" maxLength={14} erro={erros.cliente_cpf} />
              <Campo rotulo="Cidade do contrato" value={e.contrato_cidade} onChangeText={(v) => mudar('contrato_cidade', v)} maxLength={100} erro={erros.contrato_cidade} />
              <CampoAssinatura rotulo="Assinatura do cliente" quem="o cliente" valor={e.assinatura_cliente} aoMudar={(v) => mudar('assinatura_cliente', v)} erro={erros.assinatura_cliente} />
            </>
          ) : null}
        </ScrollView>
      </KeyboardAvoidingView>
      <View className="flex-row gap-3" style={{ paddingHorizontal: 20, paddingTop: 10, paddingBottom: insets.bottom + 10, borderTopWidth: 1, borderTopColor: cores.borda, backgroundColor: cores.fundo }}>
        {etapa > 1 ? <Botao titulo="Voltar" variante="fantasma" icone="chevron-back" onPress={() => setEtapa(etapa - 1)} style={{ flex: 1 }} /> : null}
        <Botao
          titulo={etapa < 8 ? 'Continuar' : 'Enviar avaliação'}
          icone={etapa < 8 ? 'chevron-forward' : 'send-outline'}
          carregando={enviar.isPending}
          desativado={(etapa === 1 && e.aparelho_liga === 'NAO') || (etapa === 4 && e.cliente_segue === 'NAO')}
          onPress={seguir}
          style={{ flex: 2 }}
        />
      </View>

      <Modal visible={leitor != null} animationType="slide" onRequestClose={() => setLeitor(null)} presentationStyle="pageSheet">
        <View style={{ flex: 1, backgroundColor: cores.fundo, padding: 20, paddingTop: 24, gap: 14 }}>
          <View className="flex-row items-center justify-between">
            <Texto variante="titulo3">{leitor === 'imei2' ? 'Ler o IMEI 2' : 'Ler o IMEI 1'}</Texto>
            <Botao titulo="Fechar" variante="fantasma" tamanho="sm" onPress={() => setLeitor(null)} />
          </View>
          <Texto variante="legenda" tom="suave">
            Aponte para o código de barras do IMEI (caixa ou Ajustes &gt; Geral &gt; Sobre em outro aparelho) ou digite.
          </Texto>
          {leitor != null ? <Leitor aoLer={lido} placeholder="IMEI (15 números)" rotuloBotao="Usar" alturaCamera={300} /> : null}
        </View>
      </Modal>
    </Tela>
  );
}
