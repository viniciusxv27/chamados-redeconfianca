import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import {
  Alternar,
  avisarResultado,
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
import { Botao, Campo, Cartao, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAcaoFinanceiro, useOpcoesFinanceiro, useTitulo } from '@/hooks/modulos/financeiro';
import { type Arquivo, type BaixaItem, type CorpoForm, financeiro, type Opcoes, type Titulo } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';

/** Pagar / receber um título (baixa) com comprovante, ou corrigir uma baixa (?baixa=<id>). */
export default function BaixarTitulo() {
  const p = useLocalSearchParams<{ titulo: string; baixa?: string }>();
  const idTitulo = Number(p.titulo);
  const idBaixa = Number(p.baixa) || 0;
  const titulo = useTitulo(idTitulo);
  const opcoes = useOpcoesFinanceiro(titulo.data?.tipo);
  const t = titulo.data;
  const baixa = t?.baixas.find((b) => b.id === idBaixa) ?? null;
  const pagar = t?.tipo === 'PAGAR';

  return (
    <TelaModulo
      titulo={idBaixa ? 'Corrigir a baixa' : pagar ? 'Pagar' : 'Receber'}
      subtitulo={t ? `${t.descricao}${t.rotulo_parcela ? ` · ${t.rotulo_parcela}` : ''}` : undefined}
      carregando={titulo.isPending || opcoes.isPending}
      erro={titulo.error ?? opcoes.error}
      aoAtualizar={() => void titulo.refetch()}
      esqueleto="detalhe">
      {t && opcoes.data ? <FormBaixa t={t} opcoes={opcoes.data} baixa={baixa} /> : null}
    </TelaModulo>
  );
}

function FormBaixa({ t, opcoes, baixa }: { t: Titulo; opcoes: Opcoes; baixa: BaixaItem | null }) {
  const pagar = t.tipo === 'PAGAR';
  // Baixa nova: hoje, a conta e a forma previstas e o saldo; correção: o que a baixa tem.
  const [dia, setDia] = useState(dataBR(baixa?.data ?? opcoes.hoje));
  const [conta, setConta] = useState<number | null>(baixa ? (baixa.conta?.id ?? null) : (t.conta_prevista?.id ?? null));
  const [forma, setForma] = useState(baixa?.forma ?? t.forma ?? '');
  // Baixa pelo valor pago (02/12/2026, financeiro/views.py:_ler_baixa): digita-se o que saiu/entrou na conta.
  const [pago, setPago] = useState(textoDoNumero(baixa ? baixa.total : t.saldo));
  const [quitar, setQuitar] = useState(false);
  const [juros, setJuros] = useState(baixa?.juros ? textoDoNumero(baixa.juros) : '');
  const [multa, setMulta] = useState(baixa?.multa ? textoDoNumero(baixa.multa) : '');
  const [desconto, setDesconto] = useState(baixa?.desconto ? textoDoNumero(baixa.desconto) : '');
  const [observacao, setObservacao] = useState(baixa?.observacao ?? '');
  const [comprovante, setComprovante] = useState<Arquivo | null>(null);
  const baixar = useAcaoFinanceiro(({ corpo, arquivo }: { corpo: CorpoForm; arquivo: Arquivo | null }) => financeiro.baixar(t.id, corpo, arquivo));
  const corrigir = useAcaoFinanceiro(({ corpo, arquivo }: { corpo: CorpoForm; arquivo: Arquivo | null }) => financeiro.editarBaixa(baixa?.id ?? 0, corpo, arquivo));

  // A mesma conta da tela da web (_campos_baixa.html): principal = pago − juros − multa + desconto. Na baixa nova,
  // pago a mais (sem juros nem multa digitados) vira juros; pago a menos é parcial, ou "Quitar" põe a diferença
  // como desconto. Na correção a web não olha o saldo.
  const r2 = (n: number) => Math.round(n * 100) / 100;
  const vPago = numeroDoTexto(pago) || 0;
  const vJuros = numeroDoTexto(juros) || 0;
  const vMulta = numeroDoTexto(multa) || 0;
  const vDesconto = numeroDoTexto(desconto) || 0;
  const saldo = baixa ? null : t.saldo;
  const excesso = saldo == null ? 0 : r2(vPago - vMulta + vDesconto - saldo);
  const jurosAuto = saldo != null && excesso > 0 && !vJuros && !vMulta ? excesso : 0;
  const principal = r2(vPago - (vJuros || jurosAuto) - vMulta + vDesconto);
  const falta = saldo == null ? 0 : r2(saldo - principal);
  const podeQuitar = falta > 0 && principal > 0;
  const quita = quitar && podeQuitar;
  const abate = quita && saldo != null ? saldo : principal;
  const ok = isoDaData(dia) && conta && forma && vPago > 0 && principal > 0;

  function salvar() {
    const corpo: CorpoForm = {
      data: isoDaData(dia),
      conta: conta!,
      forma,
      pago,
      juros,
      multa,
      desconto,
      quitar: quita,
      observacao: observacao.trim(),
    };
    const voltar = () => router.back();
    if (baixa) void avisarResultado(corrigir.mutateAsync({ corpo, arquivo: comprovante }), voltar);
    else void avisarResultado(baixar.mutateAsync({ corpo, arquivo: comprovante }), voltar);
  }

  return (
    <>
      <Cartao style={{ padding: 14, gap: 4 }}>
        <View className="flex-row justify-between">
          <Texto variante="legenda" tom="suave">
            Valor do título
          </Texto>
          <Texto variante="corpoForte">{reais(t.valor)}</Texto>
        </View>
        <View className="flex-row justify-between">
          <Texto variante="legenda" tom="suave">
            Saldo em aberto
          </Texto>
          <Texto variante="corpoForte">{reais(t.saldo)}</Texto>
        </View>
      </Cartao>
      <CampoData rotulo={pagar ? 'Data do pagamento' : 'Data do recebimento'} valor={dia} aoMudar={setDia} hoje={opcoes.hoje} />
      <Seletor
        rotulo="Conta bancária"
        placeholder="Escolha a conta"
        itens={opcoes.contas.map((c) => ({ id: c.id, nome: c.nome, detalhe: c.loja ?? undefined }))}
        valor={conta}
        aoEscolher={setConta}
      />
      <SeletorOpcao rotulo="Forma" placeholder="Escolha a forma" opcoes={opcoes.formas} valor={forma} aoEscolher={setForma} />
      <CampoValor
        rotulo="Valor pago"
        valor={pago}
        aoMudar={setPago}
        ajuda={`Digite o que ${pagar ? 'saiu da' : 'entrou na'} conta. Pago a mais, a diferença vai para juros.`}
      />
      <Secao titulo="Acréscimos e desconto">
        <CampoValor rotulo="Juros" valor={juros} aoMudar={setJuros} ajuda={jurosAuto ? `A diferença de ${reais(jurosAuto)} entra como juros.` : undefined} />
        <CampoValor rotulo="Multa" valor={multa} aoMudar={setMulta} />
        <CampoValor rotulo="Desconto" valor={desconto} aoMudar={setDesconto} />
      </Secao>
      {podeQuitar ? (
        <Alternar
          rotulo="Quitar o título"
          valor={quitar}
          aoMudar={setQuitar}
          ajuda={`A diferença de ${reais(falta)} vira desconto. Sem marcar, a baixa é parcial.`}
        />
      ) : null}
      <Campo rotulo="Observação" value={observacao} onChangeText={setObservacao} maxLength={255} />
      <EscolherArquivo rotulo={baixa?.comprovante ? 'Trocar o comprovante' : 'Comprovante (foto ou PDF)'} arquivo={comprovante} aoMudar={setComprovante} />
      <Texto variante="corpoForte">{`Abate do título ${reais(abate)}${saldo != null && !quita && falta > 0 ? ' (parcial)' : ''}`}</Texto>
      <Botao
        titulo={baixa ? 'Salvar a correção' : pagar ? 'Registrar pagamento' : 'Registrar recebimento'}
        icone="checkmark"
        desativado={!ok}
        carregando={baixar.isPending || corrigir.isPending}
        onPress={salvar}
      />
    </>
  );
}
