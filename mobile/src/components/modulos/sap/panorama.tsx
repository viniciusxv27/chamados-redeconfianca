/** A aba Panorama do estoque: números, categorias, estoque por loja, saúde da reposição, tempo parado e urgentes. */
import { View } from 'react-native';

import { Indicador } from '@/components/modulos/comum';
import { Botao, Cartao, Pressionavel, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { AberturaEstoque, Fatia, FiltroEstoque } from '@/services/modulos/sap';
import { numero } from '@/utils/dinheiro';

import { CartaoReposicao } from './itens-estoque';
import { AvisoSap, AZUL_SAP, Barra, Secao } from './pecas';

function LinhaFatia({ f, onPress }: { f: Fatia; onPress: () => void }) {
  return (
    <Pressionavel onPress={onPress} escala={0.99} style={{ paddingVertical: 10, gap: 6 }}>
      <View className="flex-row items-center gap-3">
        <View className="flex-1">
          <Texto variante="legenda">{f.rotulo}</Texto>
          {f.dica ? (
            <Texto variante="legenda" tom="fraco">
              {f.dica}
            </Texto>
          ) : null}
        </View>
        <Texto variante="corpoForte">{numero(f.qtd)}</Texto>
        <Texto variante="legenda" tom="suave">{`${Math.round(f.pct)}%`}</Texto>
      </View>
      <Barra partes={[{ pct: f.pct, cor: f.cor }]} />
    </Pressionavel>
  );
}

export function Panorama({ d, aoIr, aoTrocarLoja, aoBaixarPedido, baixando }: { d: AberturaEstoque; aoIr: (f: Partial<FiltroEstoque>) => void; aoTrocarLoja: (centro: string) => void; aoBaixarPedido: () => void; baixando: boolean }) {
  const cores = useCores();
  const { resumo, panorama, cartoes } = d;
  const onde = d.loja_nome ?? 'a rede';
  return (
    <View style={{ gap: 22 }}>
      <View className="flex-row flex-wrap gap-3">
        <Indicador rotulo="Livre para venda" valor={numero(resumo.livre)} detalhe={d.loja_nome ? `unidades em ${d.loja_nome}` : 'unidades na rede'} icone="cube-outline" cor={estado.sucesso} />
        <Indicador rotulo="Em trânsito" valor={numero(resumo.transito)} detalhe={d.loja_nome ? `a caminho de ${d.loja_nome}` : 'a caminho das lojas'} icone="car-outline" cor={estado.info} />
        {d.lp ? null : (
          <>
            <Indicador rotulo="Em ruptura" valor={numero(resumo.ruptura)} detalhe={`zerados que vendem · ${resumo.criticos} crítico(s)`} icone="alert-circle-outline" cor={estado.perigo} />
            <Indicador rotulo="Sugestão de pedido" valor={numero(resumo.sugestao)} detalhe="unidades para cobrir 30 dias" icone="cart-outline" cor={AZUL_SAP} />
          </>
        )}
      </View>

      <Secao titulo="O que você procura?" texto={`Escolha uma categoria. A barra é a fatia dela no estoque ${d.loja_nome ? 'da loja' : 'da rede'}.`}>
        <View className="flex-row flex-wrap gap-3">
          {cartoes.map((c) => (
            <Cartao key={c.nome} onPress={() => aoIr({ aba: 'disponivel', categoria: c.nome })} acessibilidade={c.nome} style={{ flexBasis: '47%', flexGrow: 1, padding: 14, gap: 8 }}>
              <Texto variante="corpoForte" numberOfLines={2}>
                {c.nome}
              </Texto>
              <Texto variante="legenda" tom="suave">
                {d.loja ? `${numero(c.loja)} na loja · ${numero(c.rede)} na rede` : `${numero(c.rede)} na rede`}
              </Texto>
              <Barra partes={[{ pct: c.pct, cor: c.cor }]} altura={6} />
              <Texto variante="legenda" tom="fraco">
                {`${c.produtos} produto(s) · ${Math.round(c.pct)}%`}
              </Texto>
            </Cartao>
          ))}
        </View>
      </Secao>

      {d.lp ? (
        <AvisoSap cor={AZUL_SAP} icone="lock-closed-outline" texto="Saldo dos centros de LP da MB52, fora do estoque que as lojas veem. Sem reposição nem tempo parado: o LP não vende pelo Vivo GO e os seriais não vêm para esses centros." />
      ) : (
        <>
          <Secao titulo="Mais urgentes" texto={`Zerados que mais vendem${d.loja ? '' : ', loja a loja'}.`}>
            {panorama.urgentes.length ? (
              <>
                {panorama.urgentes.map((r) => (
                  <CartaoReposicao key={`${r.centro}-${r.produto.material}`} i={r} comLoja={!d.loja} />
                ))}
                <Botao titulo="Ver todos os críticos" variante="fantasma" tamanho="sm" onPress={() => aoIr({ aba: 'reposicao', situacao: 'critico' })} />
              </>
            ) : (
              <Texto variante="legenda" tom="fraco">
                {d.sem_vendas ? 'Sem as vendas do Vivo GO agora.' : 'Nada zerado que esteja vendendo.'}
              </Texto>
            )}
          </Secao>

          <Secao titulo="Saúde da reposição" texto={`O que ${onde} vendeu nos últimos 90 dias.`}>
            {panorama.saude_total ? (
              <Cartao style={{ padding: 16, gap: 6 }}>
                <Barra partes={panorama.saude.map((s) => ({ pct: s.pct, cor: s.cor }))} altura={12} />
                {panorama.saude.map((s) => (
                  <LinhaFatia key={s.chave} f={s} onPress={() => aoIr({ aba: 'reposicao', situacao: s.chave })} />
                ))}
              </Cartao>
            ) : (
              <Texto variante="legenda" tom="fraco">
                {d.sem_vendas ? 'Sem as vendas do Vivo GO agora.' : 'Sem vendas nos últimos 90 dias para medir.'}
              </Texto>
            )}
            {d.sem_vendas ? null : <Botao titulo={d.loja_nome ? `O que pedir (${d.loja_nome})` : 'O que pedir por loja'} icone="download-outline" variante="secundario" carregando={baixando} onPress={aoBaixarPedido} />}
          </Secao>

          <Secao titulo="Tempo parado" texto="Seriais livres pela última movimentação no SAP.">
            {panorama.idades_total ? (
              <Cartao style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
                {panorama.idades.map((i) => (
                  <LinhaFatia key={i.chave} f={i} onPress={() => aoIr({ aba: 'detalhado', deposito: 'LVUT', idade: i.chave })} />
                ))}
              </Cartao>
            ) : (
              <Texto variante="legenda" tom="fraco">
                Nenhum serial livre com data de movimentação.
              </Texto>
            )}
          </Secao>
        </>
      )}

      <Secao titulo="Estoque por loja" texto="Livre e a caminho. Toque numa loja para ver o Panorama dela.">
        <Cartao style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
          {panorama.lojas.map((l) => (
            <Pressionavel key={l.centro} onPress={() => aoTrocarLoja(l.minha ? 'todas' : l.centro)} escala={0.99} style={{ paddingVertical: 10, gap: 6 }}>
              <View className="flex-row items-center gap-3">
                <Texto variante={l.minha ? 'corpoForte' : 'legenda'} className="flex-1" numberOfLines={1}>
                  {`${l.nome} · ${l.uf}`}
                </Texto>
                <Texto variante="legenda">{`${numero(l.livre)}${l.transito ? ` + ${numero(l.transito)}` : ''}`}</Texto>
              </View>
              <Barra
                partes={[
                  { pct: l.pct_livre, cor: l.cor },
                  { pct: l.pct_transito, cor: cores.texto3 },
                ]}
              />
            </Pressionavel>
          ))}
        </Cartao>
      </Secao>
    </View>
  );
}
