import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { Alternar, Aviso, CampoData, dataBR, EscolherComprovantes, isoDaData, ROXO_CARTOES, Secao, SeletorOpcao } from '@/components/modulos/cartoes/pecas';
import { dividirValor, ItensDaCompra } from '@/components/modulos/cartoes/itens';
import { MercadinhoNoGasto } from '@/components/modulos/cartoes/mercadinho';
import { Botao, Campo, Cartao, Chip, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoCartoes, useExtratoCartao, useOpcoesCartoes } from '@/hooks/modulos/cartoes';
import { type ArquivoLocal, cartoes, type ItemCompra, type LeituraIA, type Resgate } from '@/services/modulos/cartoes';
import { reais } from '@/utils/dinheiro';

/** "128.9" / 128.9 → "128,90" para o campo de valor. */
function valorNoCampo(v: unknown) {
  if (v === null || v === undefined || v === '') return '';
  const n = typeof v === 'number' ? v : Number(String(v).replace(/R\$|\s/g, '').replace(/\.(?=\d{3}(\D|$))/g, '').replace(',', '.'));
  return Number.isFinite(n) && n > 0 ? n.toFixed(2).replace('.', ',') : '';
}

/**
 * Lançar gasto (/cartoes/<id>/gasto/): comprovantes pela câmera, galeria ou PDF, a IA do comprovante preenche
 * (a mesma da web: insiste até achar valor, categoria e descrição) e a pessoa confere antes de lançar.
 * Lançar abre o chamado no Financeiro, como na web.
 */
export default function LancarGasto() {
  const { cartao: bruto } = useLocalSearchParams<{ cartao: string }>();
  const id = Number(bruto) || 0;
  const extrato = useExtratoCartao(id, {});
  const opcoes = useOpcoesCartoes();
  const hoje = opcoes.data?.hoje ?? '';

  const [comprovantes, setComprovantes] = useState<ArquivoLocal[]>([]);
  const [texto, setTexto] = useState('');
  const [mercadinho, setMercadinho] = useState(false);
  const [resgates, setResgates] = useState<Resgate[]>([]);
  const [valor, setValor] = useState('');
  const [parcelas, setParcelas] = useState('');
  const [data, setData] = useState('');
  const [estabelecimento, setEstabelecimento] = useState('');
  const [documento, setDocumento] = useState('');
  const [categoria, setCategoria] = useState('');
  const [novaCategoria, setNovaCategoria] = useState(false);
  const [descricao, setDescricao] = useState('');
  const [itens, setItens] = useState<ItemCompra[]>([]);
  const [ia, setIa] = useState<LeituraIA | null>(null);
  const [lendo, setLendo] = useState(false);
  const [statusIa, setStatusIa] = useState<{ texto: string; cor: string } | null>(null);
  const [erros, setErros] = useState<string[]>([]);
  const lancar = useAcaoCartoes(() =>
    cartoes.lancar(id, {
      valor,
      parcelas: Number(parcelas) || 0,
      data_gasto: isoDaData(data),
      estabelecimento: estabelecimento.trim(),
      documento_estabelecimento: documento.trim(),
      categoria_gasto: categoria.trim(),
      descricao: descricao.trim(),
      mercadinho,
      resgates,
      // A marca "É do Mercadinho" só vale com a caixa do Mercadinho marcada (como a web grava).
      itens: mercadinho ? itens.map((i) => ({ ...i, mercadinho: i.mercadinho !== false })) : itens.map(({ mercadinho: _m, ...i }) => i),
      ia_dados: ia,
      comprovantes,
    }),
  );

  const parcelasOpcoes = Array.from({ length: opcoes.data?.parcelas_max ?? 24 }, (_, i) => ({ valor: String(i + 1), rotulo: i === 0 ? 'À vista (1x)' : `${i + 1}x` }));
  const categoriasOpcoes = (opcoes.data?.categorias ?? []).map((c) => ({ valor: c, rotulo: c }));
  const valorNumero = Number(valor.replace(/\./g, '').replace(',', '.')) || 0;
  const nParcelas = Number(parcelas) || 0;
  // Compra misturada: a comparação com as Confianças usa só a parte do Mercadinho.
  const parteMercadinho = mercadinho ? (dividirValor(itens, valorNumero)?.mercadinho ?? valorNumero) : valorNumero;

  async function lerComIa() {
    if (!comprovantes.length && !texto.trim()) {
      Alert.alert('Falta o comprovante', 'Fotografe ou escolha o comprovante (ou descreva o gasto) para a IA ler.');
      return;
    }
    setLendo(true);
    setStatusIa({ texto: comprovantes.length > 1 ? `Lendo os ${comprovantes.length} comprovantes com a IA…` : 'Analisando o gasto com a IA…', cor: estado.info });
    try {
      const r = await cartoes.analisar(id, comprovantes, texto.trim(), mercadinho);
      if (r.error) {
        setStatusIa({ texto: `IA indisponível (${r.error}). Preencha os campos abaixo.`, cor: estado.perigo });
        return;
      }
      const v = valorNoCampo(r.valor);
      if (v) setValor(v);
      if (r.estabelecimento) setEstabelecimento(r.estabelecimento);
      if (r.documento) setDocumento(r.documento);
      if (r.categoria) {
        const existente = (opcoes.data?.categorias ?? []).find((c) => c.localeCompare(r.categoria!, 'pt-BR', { sensitivity: 'base' }) === 0);
        setCategoria(existente ?? r.categoria);
        setNovaCategoria(!existente);
      }
      if (r.descricao) setDescricao(r.descricao);
      if (r.data && /^\d{4}-\d{2}-\d{2}$/.test(r.data)) setData(dataBR(r.data));
      if (r.parcelas && Number(r.parcelas) >= 1) setParcelas(String(Number(r.parcelas)));
      if (r.itens?.length) setItens(r.itens);
      setIa(r);
      const faltou = r.faltou?.length ? ` Não achei: ${r.faltou.join(', ')}.` : '';
      const lidos = r.comprovantes && r.comprovantes > 1 ? ` a partir dos ${r.comprovantes} comprovantes` : '';
      setStatusIa({
        texto: `Campos preenchidos pela IA${lidos}${r.confianca ? ` (confiança: ${r.confianca})` : ''}. Revise antes de lançar.${faltou}${r.observacoes ? ` Observações: ${r.observacoes}` : ''}`,
        cor: faltou ? estado.alerta : estado.sucesso,
      });
    } catch (e) {
      setStatusIa({ texto: `Erro ao chamar a IA: ${mensagemDoErro(e)} Preencha os campos.`, cor: estado.perigo });
    } finally {
      setLendo(false);
    }
  }

  function validar() {
    const e: string[] = [];
    if (!(valorNumero > 0)) e.push('Informe um valor válido para o gasto.');
    if (!descricao.trim() && !estabelecimento.trim()) e.push('Informe ao menos a descrição ou o estabelecimento do gasto.');
    if (!nParcelas) e.push('Escolha em quantas parcelas foi a compra.');
    if (data && !isoDaData(data)) e.push('A data do gasto não existe. Use DD/MM/AAAA.');
    return e;
  }

  function enviar() {
    const e = validar();
    setErros(e);
    if (e.length) return;
    lancar.mutate(undefined, {
      onSuccess: (r) => {
        Alert.alert('Gasto lançado', r.mensagem);
        router.replace(`/modulo/cartoes/${id}` as Href);
      },
      onError: (err) => setErros(mensagemDoErro(err).split(' · ')),
    });
  }

  const cartao = extrato.data?.cartao;
  return (
    <TelaModulo
      titulo="Lançar gasto"
      subtitulo={cartao ? `${cartao.titulo} · final ${cartao.last4}` : undefined}
      carregando={extrato.isPending || opcoes.isPending}
      erro={extrato.error ?? opcoes.error}
      aoAtualizar={() => (void extrato.refetch(), void opcoes.refetch())}>
      {cartao && !cartao.ativo ? <Aviso texto="Este cartão está inativo." cor={estado.perigo} /> : null}

      <Secao titulo="1. Comprovante">
        <Cartao style={{ padding: 16, gap: 14 }}>
          <EscolherComprovantes rotulo="Nota, comprovante da maquininha ou recibo (foto ou PDF, até 6)" arquivos={comprovantes} aoMudar={setComprovantes} />
          <Campo rotulo="Descrição livre (opcional)" placeholder="Ex.: almoço com cliente, 2 pessoas" value={texto} onChangeText={setTexto} multiline />
          <Alternar rotulo="Para o Mercadinho de C$" valor={mercadinho} aoMudar={setMercadinho} ajuda="Compra de prêmio para a loja interna." />
          <Botao titulo="Preencher com a IA" icone="sparkles-outline" variante="secundario" carregando={lendo} onPress={() => void lerComIa()} />
          {statusIa ? <Aviso texto={statusIa.texto} cor={statusIa.cor} /> : null}
        </Cartao>
      </Secao>

      {mercadinho ? <MercadinhoNoGasto escolhidas={resgates} aoMudar={setResgates} valorDoGasto={parteMercadinho} /> : null}

      <Secao titulo="2. Confira os dados">
        <Cartao style={{ padding: 16, gap: 14 }}>
          <Campo rotulo="Valor (R$)" icone="cash-outline" placeholder="0,00" keyboardType="decimal-pad" value={valor} onChangeText={(v) => setValor(v.replace(/[^\d.,]/g, ''))} />
          <SeletorOpcao rotulo="Parcelas" placeholder="Em quantas vezes?" opcoes={parcelasOpcoes} valor={parcelas} aoEscolher={setParcelas} />
          {nParcelas > 1 && valorNumero > 0 ? (
            <Texto variante="legenda" tom="suave">
              {nParcelas}x de {reais(Math.round((valorNumero / nParcelas) * 100) / 100)}
            </Texto>
          ) : null}
          <CampoData rotulo="Data do gasto (vazio = hoje)" valor={data} aoMudar={setData} hoje={hoje} />
          <Campo rotulo="Estabelecimento" value={estabelecimento} onChangeText={setEstabelecimento} maxLength={200} />
          <Campo rotulo="CNPJ/CPF do estabelecimento" keyboardType="numbers-and-punctuation" value={documento} onChangeText={setDocumento} maxLength={18} ajuda="Da loja onde a compra foi feita (não o da Rede). Pode ficar em branco." />
          {novaCategoria || !categoriasOpcoes.length ? (
            <Campo rotulo="Categoria (nova)" value={categoria} onChangeText={setCategoria} maxLength={120} />
          ) : (
            <SeletorOpcao rotulo="Categoria" placeholder="Escolha a categoria" opcoes={categoriasOpcoes} valor={categoria} aoEscolher={setCategoria} />
          )}
          {categoriasOpcoes.length ? (
            <View className="flex-row">
              <Chip
                rotulo={novaCategoria ? 'Escolher uma existente' : 'Criar categoria nova'}
                ativo={novaCategoria}
                onPress={() => {
                  setNovaCategoria((n) => !n);
                  setCategoria('');
                }}
              />
            </View>
          ) : null}
          <Campo rotulo="Descrição" value={descricao} onChangeText={setDescricao} multiline />
          {itens.length ? (
            <View className="gap-1">
              <ItensDaCompra
                titulo="ITENS LIDOS"
                itens={itens}
                mercadinho={mercadinho}
                valor={valorNumero}
                limite={60}
                aoMarcar={(pos, dele) => setItens((lista) => lista.map((i, n) => (n === pos ? { ...i, mercadinho: dele } : i)))}
              />
              <Chip rotulo="Tirar os itens" ativo={false} onPress={() => setItens([])} />
            </View>
          ) : null}
        </Cartao>
      </Secao>

      {erros.map((e) => (
        <Texto key={e} variante="legenda" tom="perigo">
          {e}
        </Texto>
      ))}
      <Botao titulo="Lançar e abrir chamado" icone="checkmark-circle-outline" carregando={lancar.isPending} onPress={enviar} />
      <Texto variante="legenda" tom="fraco" style={{ color: ROXO_CARTOES }}>
        O chamado vai para o Financeiro com todos os comprovantes.
      </Texto>
    </TelaModulo>
  );
}
