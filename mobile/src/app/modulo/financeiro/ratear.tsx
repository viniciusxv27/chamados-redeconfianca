import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Alternar, avisarResultado, Aviso, confirmar, Secao, textoDoNumero } from '@/components/modulos/financeiro/pecas';
import { corpoDoRateio, EditorRateio, type LinhaRateio, linhaDoRateio, rateioOk } from '@/components/modulos/financeiro/rateio';
import { Botao, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAcaoFinanceiro, useOpcoesFinanceiro, useTitulo } from '@/hooks/modulos/financeiro';
import { type CorpoForm, financeiro, type Opcoes, type Titulo } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';

/** Ratear um título lançado entre lojas (ou refazer / tirar o rateio): o título segue um só, com a parte de cada loja. */
export default function RatearTitulo() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const titulo = useTitulo(numero);
  const opcoes = useOpcoesFinanceiro(titulo.data?.tipo);
  const t = titulo.data;

  return (
    <TelaModulo
      titulo="Ratear entre lojas"
      subtitulo={t ? `${t.descricao} · ${reais(t.valor)}` : undefined}
      carregando={titulo.isPending || opcoes.isPending}
      erro={titulo.error ?? opcoes.error}
      aoAtualizar={() => void titulo.refetch()}
      esqueleto="detalhe">
      {t && opcoes.data ? <FormRateio t={t} opcoes={opcoes.data} /> : null}
    </TelaModulo>
  );
}

function FormRateio({ t, opcoes }: { t: Titulo; opcoes: Opcoes }) {
  // Começa com o rateio que o título já tem (ou a loja dele + uma linha vazia).
  const [linhas, setLinhas] = useState<LinhaRateio[]>(() =>
    t.rateios.length
      ? t.rateios.map((r) => linhaDoRateio(r, textoDoNumero(r.valor)))
      : [
          { loja: t.loja?.id ?? null, valor: '' },
          { loja: null, valor: '' },
        ],
  );
  const [todas, setTodas] = useState(false);
  const [lojaFica, setLojaFica] = useState<number | null>(t.loja?.id ?? null);
  const acao = useAcaoFinanceiro((corpo: CorpoForm) => financeiro.ratear(t.id, corpo));
  return (
        <>
          <Aviso texto="O título continua um só (um pagamento). O rateio diz quanto é de cada loja; a loja do título vira a de maior parte." />
          <EditorRateio lojas={opcoes.lojas_rateio ?? opcoes.lojas} linhas={linhas} aoMudar={setLinhas} total={t.valor} outraLoja={opcoes.rateio_outra_loja ?? false} />
          {t.parcelas > 1 && t.pode.ratear_parcelas ? (
            <Alternar rotulo="Fazer o mesmo nas outras parcelas" valor={todas} aoMudar={setTodas} ajuda="Cada parcela recebe a divisão na mesma proporção (as canceladas ficam como estão)." />
          ) : null}
          <Botao
            titulo="Salvar rateio"
            icone="pie-chart"
            desativado={!rateioOk(linhas, t.valor)}
            carregando={acao.isPending}
            onPress={() => void avisarResultado(acao.mutateAsync({ ...corpoDoRateio(linhas), todas_parcelas: todas }), () => router.back())}
          />
          {t.rateios.length ? (
            <Secao titulo="Tirar o rateio">
              <View className="gap-3">
                <Texto variante="legenda" tom="suave">
                  O título volta para uma loja só.
                </Texto>
                <Seletor rotulo="Loja que fica com o título" placeholder="Escolha a loja" itens={opcoes.lojas} valor={lojaFica} aoEscolher={setLojaFica} />
                <Botao
                  titulo="Tirar o rateio"
                  icone="close-circle-outline"
                  variante="secundario"
                  desativado={opcoes.loja_obrigatoria && !lojaFica}
                  carregando={acao.isPending}
                  onPress={async () => {
                    if (await confirmar('Tirar o rateio?', 'O título fica todo na loja escolhida.', 'Tirar'))
                      void avisarResultado(acao.mutateAsync({ tirar: true, loja: lojaFica ?? '', todas_parcelas: todas }), () => router.back());
                  }}
                />
              </View>
            </Secao>
          ) : null}
        </>
  );
}
