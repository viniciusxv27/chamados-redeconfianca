import { router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import {
  Alternar,
  avisarResultado,
  Aviso,
  CampoData,
  CampoValor,
  dataBR,
  EscolherArquivo,
  isoDaData,
  numeroDoTexto,
  Secao,
  SeletorOpcao,
  textoDoNumero,
} from '@/components/modulos/financeiro/pecas';
import { corpoDoRateio, EditorRateio, type LinhaRateio, rateioOk, somaDoRateio } from '@/components/modulos/financeiro/rateio';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, EsqueletoLista, EstadoErro, Segmentado, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAcaoFinanceiro, useNota, useOpcoesFinanceiro, useTitulo } from '@/hooks/modulos/financeiro';
import { mensagemDoErro } from '@/services/api';
import { type Arquivo, type CorpoForm, financeiro, type TipoTitulo } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';

type Parcela = { vencimento: string; valor: string };

/**
 * Lançar título (a pagar / a receber), editar um título ou lançar uma NF-e em contas a pagar/receber.
 * ?tipo=PAGAR|RECEBER (novo) · ?id=<título> (editar) · ?nota=<NF-e> (lançar a nota, com as duplicatas dela).
 */
export default function FormularioTitulo() {
  const p = useLocalSearchParams<{ tipo?: string; id?: string; nota?: string }>();
  const idTitulo = Number(p.id) || 0;
  const idNota = Number(p.nota) || 0;
  const existente = useTitulo(idTitulo);
  const nota = useNota(idNota);
  const tipo: TipoTitulo | undefined =
    p.tipo === 'PAGAR' || p.tipo === 'RECEBER' ? p.tipo : existente.data?.tipo ?? nota.data?.previa_lancamento?.tipo ?? undefined;
  const opcoes = useOpcoesFinanceiro(tipo);
  const carregando = opcoes.isPending || (idTitulo > 0 && existente.isPending) || (idNota > 0 && nota.isPending);
  const erroCarga = opcoes.error ?? existente.error ?? nota.error;

  const titulo = idTitulo ? 'Editar título' : idNota ? 'Lançar a nota' : tipo === 'RECEBER' ? 'Nova conta a receber' : 'Nova conta a pagar';

  return (
    <Tela>
      <BarraDetalhe />
      {carregando ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo={titulo} />
          <View className="px-5">
            <EsqueletoLista quantos={4} />
          </View>
        </ScrollView>
      ) : erroCarga || !opcoes.data || !tipo ? (
        <ScrollView contentContainerStyle={{ paddingBottom: 40 }}>
          <CabecalhoGrande titulo={titulo} />
          <EstadoErro mensagem={erroCarga ? mensagemDoErro(erroCarga) : 'Não deu para abrir o formulário.'} aoTentar={() => void opcoes.refetch()} />
        </ScrollView>
      ) : (
        <Formulario titulo={titulo} tipo={tipo} idTitulo={idTitulo} idNota={idNota} />
      )}
    </Tela>
  );
}

function Formulario({ titulo, tipo, idTitulo, idNota }: { titulo: string; tipo: TipoTitulo; idTitulo: number; idNota: number }) {
  const opcoes = useOpcoesFinanceiro(tipo).data!;
  const existente = useTitulo(idTitulo).data;
  const nota = useNota(idNota).data;
  const previa = nota?.previa_lancamento ?? null;
  const base = existente ?? null;

  const [descricao, setDescricao] = useState(base?.descricao ?? previa?.descricao ?? '');
  const [valor, setValor] = useState(textoDoNumero(base?.valor ?? previa?.valor));
  const [vencimento, setVencimento] = useState(dataBR(base?.vencimento ?? previa?.vencimento ?? ''));
  const [emissao, setEmissao] = useState(dataBR(base?.emissao ?? previa?.emissao ?? opcoes.hoje));
  const comp = base?.competencia ?? previa?.competencia ?? '';
  const [competencia, setCompetencia] = useState(comp ? `${comp.slice(5, 7)}/${comp.slice(0, 4)}` : '');
  const [loja, setLoja] = useState<number | null>(base?.loja?.id ?? previa?.loja ?? (opcoes.lojas.length === 1 ? opcoes.lojas[0]!.id : null));
  const [plano, setPlano] = useState<number | null>(base?.plano?.id ?? previa?.plano ?? null);
  const [conta, setConta] = useState<number | null>(base?.conta_prevista?.id ?? previa?.conta_prevista ?? null);
  const [forma, setForma] = useState(base?.forma ?? previa?.forma ?? '');
  const [pessoa, setPessoa] = useState(base?.pessoa_nome ?? previa?.pessoa_nome ?? '');
  const [documento, setDocumento] = useState(base?.pessoa_documento ?? previa?.pessoa_documento ?? '');
  const [numeroDoc, setNumeroDoc] = useState(base?.numero_documento ?? previa?.numero_documento ?? '');
  const [codigoBarras, setCodigoBarras] = useState(base?.codigo_barras ?? '');
  const [pix, setPix] = useState(base?.pix_favorecido ?? '');
  const [observacao, setObservacao] = useState(base?.observacao ?? '');
  const [anexo, setAnexo] = useState<Arquivo | null>(null);
  const [parcelas, setParcelas] = useState('1');
  const [intervalo, setIntervalo] = useState('MENSAL');
  // 08/12/2026: "Outro intervalo (dias)" e "Escolher a data de cada parcela" (financeiro/views.py _ler_intervalo).
  const [intervaloDias, setIntervaloDias] = useState('');
  const [datasEscolhidas, setDatasEscolhidas] = useState<Record<number, string>>({});
  const [modo, setModo] = useState<'total' | 'parcela'>('total');
  const [duplicatas, setDuplicatas] = useState<Parcela[]>(() =>
    (previa?.parcelas ?? []).map((d) => ({ vencimento: dataBR(d.vencimento), valor: textoDoNumero(d.valor) })),
  );
  const [ratear, setRatear] = useState(false);
  const [recorrente, setRecorrente] = useState(false);
  const [rateio, setRateio] = useState<LinhaRateio[]>([
    { loja: null, valor: '' },
    { loja: null, valor: '' },
  ]);
  const [erros, setErros] = useState<Record<string, string>>({});

  const nParcelas = Math.max(parseInt(parcelas, 10) || 1, 1);
  // A data de cada parcela: a escolhida ou, sem ela, mês a mês a partir do 1º vencimento (a 1ª acompanha o vencimento).
  const datasParcelas = useMemo(() => {
    const iso = isoDaData(vencimento);
    return Array.from({ length: nParcelas }, (_, i) => {
      if (i === 0) return vencimento;
      if (datasEscolhidas[i] !== undefined) return datasEscolhidas[i];
      if (!iso) return '';
      const [a, m, d] = iso.split('-').map(Number);
      const alvo = new Date(a!, m! - 1 + i, 1);
      const ultimo = new Date(alvo.getFullYear(), alvo.getMonth() + 1, 0).getDate();
      alvo.setDate(Math.min(d!, ultimo));
      return dataBR(`${alvo.getFullYear()}-${String(alvo.getMonth() + 1).padStart(2, '0')}-${String(alvo.getDate()).padStart(2, '0')}`);
    });
  }, [nParcelas, vencimento, datasEscolhidas]);
  const usaDuplicatas = idNota > 0 && duplicatas.length > 0;
  // O total que o rateio tem de fechar: o mesmo que a web usa (views.py:476-479 e views_nfe.py:536-541).
  const totalRateio = useMemo(() => {
    if (usaDuplicatas) return Math.round(duplicatas.reduce((s, d) => s + (numeroDoTexto(d.valor) || 0), 0) * 100) / 100;
    const v = numeroDoTexto(valor) || 0;
    return Math.round((modo === 'parcela' && nParcelas > 1 ? v * nParcelas : v) * 100) / 100;
  }, [usaDuplicatas, duplicatas, valor, modo, nParcelas]);

  const salvarNovo = useAcaoFinanceiro(({ corpo, arquivo }: { corpo: CorpoForm; arquivo: Arquivo | null }) => financeiro.novoTitulo(corpo, arquivo));
  const salvarEdicao = useAcaoFinanceiro(({ corpo, arquivo }: { corpo: CorpoForm; arquivo: Arquivo | null }) => financeiro.editarTitulo(idTitulo, corpo, arquivo));
  const lancarNota = useAcaoFinanceiro(({ corpo, arquivo }: { corpo: CorpoForm; arquivo: Arquivo | null }) => financeiro.lancarNota(idNota, corpo, arquivo));
  const salvando = salvarNovo.isPending || salvarEdicao.isPending || lancarNota.isPending;

  function validar() {
    const e: Record<string, string> = {};
    if (!descricao.trim()) e.descricao = 'Descreva o título.';
    if (!usaDuplicatas) {
      if (!(numeroDoTexto(valor) > 0)) e.valor = 'Informe o valor.';
      if (!isoDaData(vencimento)) e.vencimento = 'Informe a data de vencimento (DD/MM/AAAA).';
    } else if (duplicatas.some((d) => !isoDaData(d.vencimento) || !(numeroDoTexto(d.valor) > 0))) {
      e.duplicatas = 'Cada parcela precisa de vencimento e valor.';
    }
    if (emissao && !isoDaData(emissao)) e.emissao = 'Data inválida.';
    if (!idTitulo && !usaDuplicatas && nParcelas > 1 && intervalo === 'DIAS') {
      const n = parseInt(intervaloDias, 10);
      if (!(n >= 1 && n <= 366)) e.intervalo = 'Informe de 1 a 366 dias entre as parcelas.';
    }
    if (!idTitulo && !usaDuplicatas && nParcelas > 1 && intervalo === 'DATAS') {
      const isos = datasParcelas.map(isoDaData);
      if (isos.some((x) => !x)) e.intervalo = `Informe a data de cada uma das ${nParcelas} parcelas (DD/MM/AAAA).`;
      else if (isos.some((x, i) => i > 0 && x < isos[i - 1]!)) e.intervalo = 'As datas das parcelas precisam estar em ordem (da primeira para a última).';
    }
    // 08/12/2026 (web): conta a pagar não entra sem plano de contas (é ele que classifica a despesa).
    if (tipo === 'PAGAR' && !plano) e.plano = 'Escolha o plano de contas: é ele que classifica a despesa.';
    if (competencia && !/^\d{2}\/\d{4}$/.test(competencia)) e.competencia = 'Use MM/AAAA.';
    if (!ratear && opcoes.loja_obrigatoria && !loja && !(existente?.rateios.length ?? 0)) e.loja = 'Escolha a loja do título.';
    if (ratear && !rateioOk(rateio, totalRateio)) e.rateio = 'Acerte o rateio: lojas diferentes (digite o nome da outra loja) e a soma igual ao valor.';
    // Como a web (financeiro/views.py:titulo_novo): conta recorrente é lançada uma por mês.
    if (recorrente && nParcelas > 1) e.recorrente = 'Conta recorrente é lançada uma por mês: deixe 1 parcela (ou desmarque "Recorrente").';
    const doc = documento.replace(/\D/g, '');
    if (doc && doc.length !== 11 && doc.length !== 14) e.documento = 'O CNPJ/CPF precisa ter 11 ou 14 dígitos.';
    setErros(e);
    return Object.keys(e).length === 0;
  }

  function salvar() {
    if (!validar()) return;
    const corpo: CorpoForm = {
      tipo,
      descricao: descricao.trim(),
      valor: valor.trim(),
      vencimento: isoDaData(vencimento),
      emissao: isoDaData(emissao),
      competencia: competencia ? `${competencia.slice(3)}-${competencia.slice(0, 2)}` : '',
      loja: ratear ? '' : (loja ?? ''),
      plano: plano ?? '',
      conta_prevista: conta ?? '',
      forma,
      pessoa_nome: pessoa.trim(),
      pessoa_documento: documento,
      numero_documento: numeroDoc.trim(),
      codigo_barras: codigoBarras,
      pix_favorecido: pix.trim(),
      observacao: observacao.trim(),
    };
    if (!idTitulo) {
      Object.assign(corpo, { parcelas: nParcelas, intervalo, valor_modo: modo });
      if (nParcelas > 1 && intervalo === 'DIAS') corpo.intervalo_dias = intervaloDias;
      if (nParcelas > 1 && intervalo === 'DATAS') corpo.parcela_data = datasParcelas.map(isoDaData);
      if (ratear) Object.assign(corpo, { ratear: '1', ...corpoDoRateio(rateio) });
      if (recorrente && podeRecorrente) corpo.recorrente = '1';
    }
    if (usaDuplicatas) {
      corpo.parcela_vencimento = duplicatas.map((d) => isoDaData(d.vencimento));
      corpo.parcela_valor = duplicatas.map((d) => d.valor.trim());
    }
    const voltar = () => router.back();
    if (idTitulo) void avisarResultado(salvarEdicao.mutateAsync({ corpo, arquivo: anexo }), voltar);
    else if (idNota) void avisarResultado(lancarNota.mutateAsync({ corpo, arquivo: anexo }), voltar);
    else
      void avisarResultado(salvarNovo.mutateAsync({ corpo, arquivo: anexo }), (f) => {
        if (f.ids?.length === 1) router.replace(`/modulo/financeiro/titulo/${f.ids[0]}` as never);
        else voltar();
      });
  }

  const pagar = tipo === 'PAGAR';
  // "Recorrente" (03/12/2026): só no lançamento novo de conta a pagar (não na edição nem ao lançar a NF-e).
  const podeRecorrente = !idTitulo && !idNota && !!opcoes.pode_recorrente;
  // Com "Outra loja (digitar)…" o rateio vale mesmo para quem tem uma loja só (a web mostra o botão sempre).
  const podeRatear = (opcoes.lojas_rateio ?? opcoes.lojas).length > 1 || !!opcoes.rateio_outra_loja;
  return (
    <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={{ paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <CabecalhoGrande titulo={titulo} subtitulo={idNota && nota ? `NF ${nota.numero ?? ''} · ${nota.dest_nome}` : pagar ? 'Contas a pagar' : 'Contas a receber'} />
        <View style={{ paddingHorizontal: 20, gap: 18 }}>
          {idNota ? <Aviso texto={`A nota vira ${pagar ? 'conta a pagar' : 'conta a receber'}; sem anexo, vai junto o XML da nota.`} /> : null}
          <Campo rotulo="Descrição" value={descricao} onChangeText={setDescricao} erro={erros.descricao} maxLength={200} />
          <Campo rotulo={pagar ? 'Fornecedor' : 'Cliente'} value={pessoa} onChangeText={setPessoa} maxLength={200} />
          <Campo rotulo="CNPJ/CPF" value={documento} onChangeText={(v) => setDocumento(v.replace(/\D/g, '').slice(0, 14))} keyboardType="number-pad" erro={erros.documento} />

          {usaDuplicatas ? (
            <Secao titulo="Parcelas da nota (duplicatas)">
              {duplicatas.map((d, i) => (
                <View key={i} className="gap-2">
                  <Texto variante="legenda" tom="suave">{`Parcela ${i + 1}`}</Texto>
                  <CampoData rotulo="Vencimento" valor={d.vencimento} atalhos={false} aoMudar={(v) => setDuplicatas((l) => l.map((x, j) => (j === i ? { ...x, vencimento: v } : x)))} />
                  <CampoValor rotulo="Valor" valor={d.valor} aoMudar={(v) => setDuplicatas((l) => l.map((x, j) => (j === i ? { ...x, valor: v } : x)))} />
                </View>
              ))}
              {erros.duplicatas ? (
                <Texto variante="legenda" tom="perigo">
                  {erros.duplicatas}
                </Texto>
              ) : null}
              <Texto variante="legenda" tom="fraco">{`Total ${reais(totalRateio)}`}</Texto>
            </Secao>
          ) : (
            <>
              <CampoValor rotulo={!idTitulo && modo === 'parcela' && nParcelas > 1 ? 'Valor de cada parcela' : 'Valor'} valor={valor} aoMudar={setValor} erro={erros.valor} />
              <CampoData rotulo={!idTitulo && nParcelas > 1 ? 'Vencimento da 1ª parcela' : 'Vencimento'} valor={vencimento} aoMudar={setVencimento} hoje={opcoes.hoje} erro={erros.vencimento} />
            </>
          )}

          {!idTitulo && !usaDuplicatas ? (
            <Secao titulo="Parcelas">
              <Campo rotulo="Quantas parcelas" value={parcelas} onChangeText={(v) => setParcelas(v.replace(/\D/g, '').slice(0, 3))} keyboardType="number-pad" />
              {nParcelas > 1 ? (
                <>
                  <Segmentado
                    opcoes={[
                      { valor: 'total', rotulo: 'Valor é o total' },
                      { valor: 'parcela', rotulo: 'Valor é de cada parcela' },
                    ]}
                    valor={modo}
                    aoMudar={setModo}
                  />
                  <SeletorOpcao rotulo="Intervalo" placeholder="Mensal" opcoes={opcoes.intervalos} valor={intervalo} aoEscolher={setIntervalo} />
                  {intervalo === 'DIAS' ? (
                    <Campo
                      rotulo="A cada quantos dias"
                      value={intervaloDias}
                      onChangeText={(v) => setIntervaloDias(v.replace(/\D/g, '').slice(0, 3))}
                      keyboardType="number-pad"
                      placeholder="Ex.: 45"
                      ajuda="De 1 a 366 dias entre uma parcela e a próxima."
                    />
                  ) : null}
                  {intervalo === 'DATAS'
                    ? datasParcelas.map((d, i) =>
                        i === 0 ? (
                          <Texto key={i} variante="legenda" tom="fraco">{`Parcela 1: ${vencimento || '—'} (o 1º vencimento)`}</Texto>
                        ) : (
                          <CampoData key={i} rotulo={`Parcela ${i + 1}`} valor={d} atalhos={false} aoMudar={(v) => setDatasEscolhidas((atual) => ({ ...atual, [i]: v }))} />
                        ),
                      )
                    : null}
                  {erros.intervalo ? (
                    <Texto variante="legenda" tom="perigo">
                      {erros.intervalo}
                    </Texto>
                  ) : null}
                </>
              ) : null}
              {podeRecorrente ? (
                <>
                  <Alternar
                    rotulo="Recorrente"
                    valor={recorrente}
                    aoMudar={setRecorrente}
                    ajuda="Esta conta volta todo mês, no mesmo dia do vencimento: o portal lança sozinho o título de cada mês. Para parar, desative em Despesas recorrentes."
                  />
                  {erros.recorrente ? (
                    <Texto variante="legenda" tom="perigo">
                      {erros.recorrente}
                    </Texto>
                  ) : null}
                </>
              ) : null}
            </Secao>
          ) : null}

          <Secao titulo="Loja e classificação">
            {!idTitulo && podeRatear ? (
              <Alternar rotulo="Ratear entre lojas" valor={ratear} aoMudar={setRatear} ajuda="Cada loja recebe um valor em R$; a soma tem de fechar o valor do lançamento." />
            ) : null}
            {ratear ? (
              <>
                <EditorRateio lojas={opcoes.lojas_rateio ?? opcoes.lojas} linhas={rateio} aoMudar={setRateio} total={totalRateio} outraLoja={opcoes.rateio_outra_loja ?? false} />
                {erros.rateio ? (
                  <Texto variante="legenda" tom="perigo">
                    {erros.rateio}
                  </Texto>
                ) : null}
                <Texto variante="legenda" tom="fraco">{`Soma das lojas: ${reais(somaDoRateio(rateio))}`}</Texto>
              </>
            ) : existente?.rateios.length ? (
              <Aviso texto="Este título está rateado entre lojas. Para mudar a divisão, use Editar rateio na tela do título." />
            ) : (
              <Seletor rotulo="Loja" placeholder={opcoes.loja_obrigatoria ? 'Escolha a loja' : 'Sem loja'} itens={opcoes.lojas} valor={loja} aoEscolher={setLoja} erro={erros.loja} />
            )}
            <Seletor rotulo={tipo === 'PAGAR' ? 'Plano de contas (obrigatório)' : 'Plano de contas'} placeholder="Escolha a conta" itens={opcoes.planos} valor={plano} aoEscolher={setPlano} erro={erros.plano} />
            <Seletor
              rotulo="Conta prevista"
              placeholder="Escolha a conta bancária"
              itens={opcoes.contas.map((c) => ({ id: c.id, nome: c.nome, detalhe: c.loja ?? undefined }))}
              valor={conta}
              aoEscolher={setConta}
            />
            <SeletorOpcao rotulo="Forma prevista" placeholder="Escolha a forma" opcoes={opcoes.formas} valor={forma} aoEscolher={setForma} />
          </Secao>

          <Secao titulo="Documento">
            <Campo rotulo="Nº do documento" value={numeroDoc} onChangeText={setNumeroDoc} maxLength={60} />
            <CampoData rotulo="Emissão" valor={emissao} aoMudar={setEmissao} atalhos={false} erro={erros.emissao} />
            <Campo
              rotulo="Competência"
              placeholder="MM/AAAA"
              value={competencia}
              keyboardType="number-pad"
              maxLength={7}
              onChangeText={(v) => {
                const d = v.replace(/\D/g, '').slice(0, 6);
                setCompetencia(d.length > 2 ? `${d.slice(0, 2)}/${d.slice(2)}` : d);
              }}
              erro={erros.competencia}
            />
            {pagar ? (
              <>
                <Campo rotulo="Linha digitável" value={codigoBarras} onChangeText={(v) => setCodigoBarras(v.replace(/\D/g, '').slice(0, 60))} keyboardType="number-pad" />
                <Campo rotulo="Chave PIX do favorecido" value={pix} onChangeText={setPix} autoCapitalize="none" maxLength={120} />
              </>
            ) : null}
            <Campo rotulo="Observação" value={observacao} onChangeText={setObservacao} multiline />
            <EscolherArquivo rotulo={existente?.anexo ? 'Trocar o anexo (boleto, nota, contrato…)' : 'Anexo (boleto, nota, contrato…)'} arquivo={anexo} aoMudar={setAnexo} />
          </Secao>

          <Botao titulo={idTitulo ? 'Salvar' : idNota ? 'Lançar' : 'Lançar título'} icone="checkmark" carregando={salvando} onPress={salvar} />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
