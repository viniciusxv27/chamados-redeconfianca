/**
 * "Para qual compra do Mercadinho foi?" (14/12/2026): busca os resgates por ID, comprador ou prêmio, escolhe quantos
 * precisar e mostra compradores, IDs, total de Confianças e a conversão em dinheiro (duas taxas: item que a rede
 * vende e os demais). O SUPERADMIN muda as taxas aqui. O servidor refaz a conta ao lançar.
 */
import { useEffect, useState } from 'react';
import { Alert, View } from 'react-native';

import { LinhaValor, mensagemDoErro } from '@/components/modulos/comum';
import { Alternar, Aviso, Folha, Secao } from '@/components/modulos/cartoes/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Icone, Pressionavel, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useResgatesMercadinho } from '@/hooks/modulos/cartoes';
import { useCores } from '@/providers/tema';
import { cartoes, type Resgate, type TaxasMercadinho } from '@/services/modulos/cartoes';
import { numero, reais } from '@/utils/dinheiro';

const cs = (v: number) => `C$ ${numero(v, v % 1 ? 2 : 0)}`;
const taxaTexto = (v: number) => v.toLocaleString('pt-BR', { maximumFractionDigits: 2 });
const convertido = (r: Resgate, t: TaxasMercadinho) => Math.round((r.confiancas / (r.rede ? t.rede : t.fora)) * 100) / 100;

export function MercadinhoNoGasto({ escolhidas, aoMudar, valorDoGasto }: { escolhidas: Resgate[]; aoMudar: (r: Resgate[]) => void; valorDoGasto: number }) {
  const cores = useCores();
  const [texto, setTexto] = useState('');
  const [busca, setBusca] = useState('');
  const [taxasAbertas, setTaxasAbertas] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setBusca(texto.trim()), 350);
    return () => clearTimeout(t);
  }, [texto]);
  const { data, isPending, error, refetch } = useResgatesMercadinho(busca, true);

  const taxas = data?.taxas ?? { fora: 5.5, rede: 5 };
  const livres = (data?.resgates ?? []).filter((r) => !escolhidas.some((e) => e.id === r.id));
  const compradores = [...new Set(escolhidas.map((r) => r.comprador))];
  const totalReais = Math.round(escolhidas.reduce((s, r) => s + convertido(r, taxas), 0) * 100) / 100;
  const dif = Math.round((totalReais - valorDoGasto) * 100) / 100;

  function escolher(r: Resgate) {
    if (escolhidas.length >= (data?.maximo ?? 30)) return Alert.alert('Limite de compras', `No máximo ${data?.maximo ?? 30} compras do Mercadinho por gasto.`);
    aoMudar([...escolhidas, r]);
    setTexto('');
  }

  return (
    <Secao titulo="Compras do Mercadinho">
      <Cartao style={{ padding: 16, gap: 14 }}>
        <Campo
          rotulo="Para qual compra do Mercadinho foi?"
          icone="search"
          placeholder="ID, comprador ou prêmio"
          value={texto}
          onChangeText={setTexto}
          autoCorrect={false}
          ajuda="Escolha quantas precisar, de uma ou várias pessoas. Se for só para o estoque, deixe vazio."
        />
        {error ? <Aviso texto={mensagemDoErro(error)} cor={estado.perigo} /> : null}
        {isPending ? (
          <Texto variante="legenda" tom="fraco">
            Buscando…
          </Texto>
        ) : null}
        <View>
          {livres.slice(0, texto.trim() ? 12 : 4).map((r) => (
            <Pressionavel key={r.id} onPress={() => escolher(r)} escala={0.985} accessibilityLabel={`Escolher a compra ${r.id} de ${r.comprador}`} style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
              <Icone nome="add-circle-outline" tamanho={20} cor={estado.sucesso} />
              <View className="flex-1">
                <Texto variante="corpoForte" numberOfLines={1}>{`#${r.id} · ${r.comprador}`}</Texto>
                <Texto variante="legenda" tom="fraco" numberOfLines={2}>
                  {[r.premio, r.data, r.status, r.outro_gasto ? 'já em outro gasto' : null].filter(Boolean).join(' · ')}
                </Texto>
              </View>
              <Texto variante="legenda">{cs(r.confiancas)}</Texto>
            </Pressionavel>
          ))}
          {data && !livres.length && texto.trim() ? (
            <Texto variante="legenda" tom="fraco">
              Nenhuma compra do Mercadinho encontrada.
            </Texto>
          ) : null}
        </View>
      </Cartao>

      {escolhidas.map((r) => (
        <Cartao key={r.id} style={{ padding: 14, gap: 8 }}>
          <View className="flex-row items-start gap-2">
            <View className="flex-1">
              <Texto variante="corpoForte">{`#${r.id} · ${r.comprador}`}</Texto>
              <Texto variante="legenda" tom="fraco">
                {r.premio}
              </Texto>
            </View>
            <BotaoIcone icone="close" rotulo={`Tirar a compra ${r.id}`} onPress={() => aoMudar(escolhidas.filter((e) => e.id !== r.id))} />
          </View>
          {r.outro_gasto ? <Aviso texto="Já está em outro gasto do cartão: confira se não é repetido." cor={estado.alerta} /> : null}
          <Alternar rotulo="A rede vende" valor={r.rede} aoMudar={(rede) => aoMudar(escolhidas.map((e) => (e.id === r.id ? { ...e, rede } : e)))} />
          <Texto variante="legenda" tom="suave">{`${cs(r.confiancas)} = ${reais(convertido(r, taxas))}`}</Texto>
        </Cartao>
      ))}

      {escolhidas.length ? (
        <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
          <LinhaValor rotulo="Compradores" valor={compradores.join(', ')} />
          <LinhaValor rotulo="ID da(s) compra(s)" valor={escolhidas.map((r) => `#${r.id}`).join(', ')} />
          <LinhaValor rotulo="Total de Confianças gastas" valor={cs(escolhidas.reduce((s, r) => s + r.confiancas, 0))} destaque />
          <LinhaValor rotulo="Convertidas em dinheiro" valor={reais(totalReais)} destaque cor={estado.sucesso} />
          {valorDoGasto > 0 ? (
            <Texto variante="legenda" tom="suave" style={{ paddingBottom: 10 }}>
              {dif ? `O gasto (${reais(valorDoGasto)}) ficou ${reais(Math.abs(dif))} ${dif > 0 ? 'abaixo' : 'acima'} das Confianças convertidas.` : `O gasto (${reais(valorDoGasto)}) é igual às Confianças convertidas.`}
            </Texto>
          ) : null}
        </Cartao>
      ) : null}

      <Texto variante="legenda" tom="fraco">{`R$ 1,00 = ${taxaTexto(taxas.rede)} C$ em item que a rede vende e ${taxaTexto(taxas.fora)} C$ nos demais.`}</Texto>
      {data?.pode_mudar_taxas ? <Botao titulo="Mudar a conversão" icone="swap-horizontal" variante="fantasma" tamanho="sm" onPress={() => setTaxasAbertas(true)} /> : null}
      <FolhaTaxas key={`${taxasAbertas}`} aberta={taxasAbertas} taxas={taxas} aoFechar={() => setTaxasAbertas(false)} aoSalvar={() => void refetch()} />
    </Secao>
  );
}

function FolhaTaxas({ aberta, taxas, aoFechar, aoSalvar }: { aberta: boolean; taxas: TaxasMercadinho; aoFechar: () => void; aoSalvar: () => void }) {
  const [rede, setRede] = useState(taxaTexto(taxas.rede));
  const [fora, setFora] = useState(taxaTexto(taxas.fora));
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState('');

  async function salvar() {
    setSalvando(true);
    setErro('');
    try {
      const r = await cartoes.mudarTaxas({ rede, fora });
      aoSalvar();
      aoFechar();
      Alert.alert('Conversão do Mercadinho', r.mensagem);
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setSalvando(false);
    }
  }

  return (
    <Folha aberta={aberta} titulo="Conversão do Mercadinho" aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave">
        Quantas Confianças valem R$ 1,00. Vale para os próximos gastos.
      </Texto>
      <Campo rotulo="Item que a rede vende" keyboardType="decimal-pad" value={rede} onChangeText={setRede} />
      <Campo rotulo="Demais itens" keyboardType="decimal-pad" value={fora} onChangeText={setFora} />
      {erro ? (
        <Texto variante="legenda" tom="perigo">
          {erro}
        </Texto>
      ) : null}
      <Botao titulo="Salvar conversão" carregando={salvando} onPress={() => void salvar()} />
    </Folha>
  );
}
