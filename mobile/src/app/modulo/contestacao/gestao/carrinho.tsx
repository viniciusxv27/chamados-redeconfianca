import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Aviso, COR_CONTESTACAO, confirmar, FolhaTexto, Secao } from '@/components/modulos/contestacao/pecas';
import { Botao, Campo, Cartao, Chip, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoGestao, useCarrinhoGestor } from '@/hooks/modulos/contestacao';
import { mensagemDoErro } from '@/services/api';
import { type CarrinhoGestor, contestacaoGestao, type Decisao, type ItemCarrinhoGestor } from '@/services/modulos/contestacao';
import { reais } from '@/utils/dinheiro';

const COR_DECISAO: Record<Decisao, string> = { approved: estado.sucesso, approved_and_contested: estado.info, rejected: estado.perigo };

/**
 * Carrinho do gestor (DecisaoNoCarrinho): as decisões ficam guardadas no servidor; aplicar faz o
 * mesmo que os botões de cada contestação e só tira do carrinho o que foi aplicado.
 */
export default function CarrinhoDoGestor() {
  const consulta = useCarrinhoGestor();
  const c = consulta.data;
  const [padrao, setPadrao] = useState('');
  const [parecer, setParecer] = useState<ItemCarrinhoGestor | null>(null);
  const [resultado, setResultado] = useState<CarrinhoGestor | null>(null);
  const trocar = useAcaoGestao((v: { id: number; decisao: Decisao }) => contestacaoGestao.carrinhoSalvar([v.id], v.decisao));
  const observacao = useAcaoGestao((v: { id: number; texto: string }) => contestacaoGestao.carrinhoObservacao(v.id, v.texto));
  const remover = useAcaoGestao((v: { ids: number[]; todos?: boolean }) => contestacaoGestao.carrinhoRemover(v.ids, v.todos));
  const aplicar = useAcaoGestao((texto: string) => contestacaoGestao.carrinhoAplicar(texto));

  async function aplicarTudo() {
    if (!c) return;
    const resumo = (c.decisoes ?? []).map((d) => `${c.conta[d.valor as Decisao] ?? 0} ${d.rotulo.toLowerCase()}`).join(', ');
    if (!(await confirmar('Aplicar o carrinho', `Aplicar ${c.total} decisão(ões): ${resumo}?`, 'Aplicar'))) return;
    try {
      setResultado(await aplicar.mutateAsync(padrao.trim()));
    } catch (erro) {
      Alert.alert('Não deu certo', mensagemDoErro(erro));
    }
  }

  return (
    <TelaModulo
      titulo="Carrinho do gestor"
      subtitulo="Contestação"
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}>
      {resultado ? (
        <Aviso
          texto={`${resultado.aplicadas?.length ?? 0} aplicada(s).${resultado.falhas?.length ? ` Não aplicadas: ${resultado.falhas.map((f) => `#${f.id} ${f.motivo}`).join(' ')}` : ''}`}
          cor={resultado.falhas?.length ? estado.alerta : estado.sucesso}
          icone="checkmark-done-outline"
        />
      ) : null}
      {c ? (
        c.itens.length ? (
          <>
            <Campo rotulo="Parecer para quem está sem parecer (opcional)" value={padrao} onChangeText={setPadrao} multiline />
            <Botao titulo={`Aplicar ${c.total}`} icone="flash-outline" carregando={aplicar.isPending} onPress={() => void aplicarTudo()} />
            <Secao
              titulo={`NO CARRINHO (${c.total})`}
              direita={
                <Botao
                  titulo="Esvaziar"
                  variante="fantasma"
                  tamanho="sm"
                  larguraTotal={false}
                  onPress={async () => {
                    if (await confirmar('Esvaziar', 'Tirar todas as decisões do carrinho?', 'Esvaziar', true)) remover.mutate({ ids: [], todos: true });
                  }}
                />
              }>
              {c.itens.map((i) => (
                <Cartao key={i.id} onPress={() => router.push(`/modulo/contestacao/contestacao/${i.id}` as Href)} style={{ padding: 14, gap: 8 }}>
                  <View className="flex-row items-start justify-between gap-2">
                    <View className="flex-1 gap-0.5">
                      <Texto variante="corpoForte" numberOfLines={1}>
                        #{i.id} · {i.cliente || i.vendedor}
                      </Texto>
                      <Texto variante="legenda" tom="suave" numberOfLines={1}>
                        {[i.filial, i.vendedor, i.pilar].filter(Boolean).join(' · ')}
                      </Texto>
                    </View>
                    <Texto variante="corpoForte">{reais(i.receita)}</Texto>
                  </View>
                  <View className="flex-row flex-wrap gap-2">
                    <Selo texto={i.decisao_rotulo} cor={COR_DECISAO[i.decisao] ?? COR_CONTESTACAO} />
                    {!i.pendente ? <Selo texto={`Já ${i.status.toLowerCase()}`} cor={estado.alerta} ponto={false} /> : null}
                  </View>
                  {i.observacao ? (
                    <Texto variante="legenda" tom="suave">
                      Parecer: {i.observacao}
                    </Texto>
                  ) : null}
                  <View className="flex-row flex-wrap gap-2">
                    {c.decisoes.map((d) => (
                      <Chip key={d.valor} rotulo={d.rotulo} ativo={i.decisao === d.valor} onPress={() => trocar.mutate({ id: i.id, decisao: d.valor as Decisao })} />
                    ))}
                  </View>
                  <View className="flex-row gap-2">
                    <Botao titulo="Parecer" icone="create-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setParecer(i)} />
                    <Botao titulo="Tirar" icone="trash-outline" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => remover.mutate({ ids: [i.id] })} />
                  </View>
                </Cartao>
              ))}
            </Secao>
          </>
        ) : (
          <EstadoVazio icone="cart-outline" titulo="Carrinho vazio" texto="Marque contestações pendentes em Gerenciar para decidir várias de uma vez." />
        )
      ) : null}
      <FolhaTexto
        aberta={parecer != null}
        titulo={`Parecer da #${parecer?.id ?? ''}`}
        rotulo="Parecer"
        inicial={parecer?.observacao}
        botao="Salvar parecer"
        carregando={observacao.isPending}
        aoFechar={() => setParecer(null)}
        aoConfirmar={(texto) => {
          if (!parecer) return;
          observacao.mutate({ id: parecer.id, texto }, { onSuccess: () => setParecer(null), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
        }}
      />
    </TelaModulo>
  );
}
