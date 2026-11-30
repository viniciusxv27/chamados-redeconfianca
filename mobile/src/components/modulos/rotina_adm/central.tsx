/** Blocos da central da loja: contagem LVUT por categoria e o Renova (avaliações e ZVNB do SAP). */
import { Alert, View } from 'react-native';

import { Botao, Cartao, Selo, Texto } from '@/components/ui';
import { useIniciarContagem } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import type { Categoria, CategoriaEstoque, Central } from '@/services/modulos/rotina_adm';
import { abrirNoPortal } from '@/utils/links';

import { avisarErro, COR_CATEGORIA, COR_TOM, dataCurta, dataHoraCurta, ICONE_CATEGORIA, IconeRedondo, ir, Mini, plural } from './pecas';

/** Começar a contagem por bipagem: o mesmo aviso da web ("não pode ser parada nem abandonada"). */
export function useComecarContagem(loja: number | null) {
  const iniciar = useIniciarContagem();
  function comecar(categoria: Categoria, nome: string, nomeLoja?: string) {
    Alert.alert(
      `Contagem · ${nome}`,
      `A lista do que contar vem do SAP: tudo que está no depósito LVUT${nomeLoja ? ` da ${nomeLoja}` : ''} nesta categoria, na última carga. Bipe o serial/IMEI de cada unidade (ou o código do produto, quando ele não tem serial).\n\nDepois de começar, a contagem não pode ser parada nem abandonada: só sai dela finalizando. Cada bip fica salvo na hora.`,
      [
        { text: 'Agora não', style: 'cancel' },
        {
          text: 'Começar a contagem',
          onPress: () =>
            iniciar.mutate(
              { categoria, loja },
              {
                onSuccess: (r) => ir('/modulo/rotina_adm/contagem/[id]', { id: r.contagem.id }),
                // Já tem outra contagem aberta? A mensagem da web diz qual; a central mostra o atalho para ela.
                onError: (e) => avisarErro(e, 'Não deu para começar'),
              },
            ),
        },
      ],
    );
  }
  return { comecar, iniciando: iniciar.isPending, categoriaIniciando: iniciar.variables?.categoria ?? null };
}

export function CartaoCategoria({
  c,
  podeMarcar,
  aoComecar,
  iniciando,
}: {
  c: CategoriaEstoque;
  podeMarcar: boolean;
  aoComecar: () => void;
  iniciando: boolean;
}) {
  const cor = COR_CATEGORIA[c.chave];
  const u = c.ultima;
  return (
    <Cartao style={{ padding: 14, gap: 10 }}>
      <View className="flex-row items-center gap-3">
        <IconeRedondo icone={ICONE_CATEGORIA[c.chave]} cor={cor} />
        <View className="flex-1 gap-1">
          <Texto variante="corpoForte" numberOfLines={1}>
            {c.nome}
          </Texto>
          <View className="flex-row">
            <Selo texto={c.status} cor={COR_TOM[c.tom]} />
          </View>
        </View>
      </View>
      <Texto variante="legenda" tom="suave">
        {u
          ? `Última: ${dataCurta(u.data)}${u.feito_por_curto ? ` · ${u.feito_por_curto}` : ''} · ${u.divergencias ? plural(u.divergencias, 'divergência', 'divergências') : 'bateu tudo'}`
          : 'Nenhuma contagem nos últimos 90 dias.'}
      </Texto>
      {c.aberta ? (
        <View className="gap-1">
          <Botao
            titulo={`Continuar contagem · ${c.aberta.lidas}/${c.aberta.total}`}
            icone="barcode-outline"
            onPress={() => ir('/modulo/rotina_adm/contagem/[id]', { id: c.aberta?.id })}
            larguraTotal
          />
          <Texto variante="legenda" tom="fraco">
            Em andamento desde {dataHoraCurta(c.aberta.iniciada_em)}
            {c.aberta.iniciada_por ? ` · ${c.aberta.iniciada_por}` : ''}
          </Texto>
        </View>
      ) : podeMarcar ? (
        <Botao
          titulo={c.em_dia ? 'Registrar outra' : 'Registrar contagem'}
          icone="barcode-outline"
          variante={c.em_dia ? 'secundario' : 'primario'}
          carregando={iniciando}
          onPress={aoComecar}
          larguraTotal
        />
      ) : null}
    </Cartao>
  );
}

export function BlocoRenova({ d }: { d: Central }) {
  const cores = useCores();
  const r = d.renova;
  const s = d.sap_renova;
  return (
    <View className="gap-3">
      {r?.disponivel ? (
        <Cartao style={{ padding: 16, gap: 12 }}>
          <View className="flex-row items-center justify-between gap-2">
            <Texto variante="corpoForte">Renova · avaliações</Texto>
            <Texto variante="legenda" tom="marca" onPress={() => void abrirNoPortal(r.url_web, 'Renova')}>
              Abrir no Renova
            </Texto>
          </View>
          <Mini
            itens={[
              { rotulo: 'no mês', valor: r.no_mes },
              { rotulo: 'aguardando gerente', valor: r.a_aprovar, cor: r.a_aprovar ? COR_TOM.amarelo : undefined },
              { rotulo: 'aguardando chegada', valor: r.aguardando, cor: r.aguardando ? COR_TOM.azul : undefined },
              { rotulo: 'não chegaram', valor: r.nao_chegaram, cor: r.nao_chegaram ? COR_TOM.vermelho : undefined },
            ]}
          />
          {r.recentes.map((x) => (
            <Cartao key={x.id} onPress={() => void abrirNoPortal(x.url_web, x.codigo)} style={{ padding: 12, flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: cores.superficie2 }}>
              <View className="flex-1 gap-0.5">
                <Texto variante="corpoForte" numberOfLines={1}>
                  {x.codigo} · {x.aparelho}
                </Texto>
                <Texto variante="legenda" tom="suave" numberOfLines={1}>
                  {dataCurta(x.data)}
                  {x.vendedor ? ` · ${x.vendedor}` : ''}
                </Texto>
              </View>
              <Selo texto={x.situacao} cor={COR_TOM[x.tom] ?? COR_TOM.cinza} />
            </Cartao>
          ))}
          {!r.recentes.length ? (
            <Texto variante="legenda" tom="fraco">
              Nenhuma avaliação feita na loja.
            </Texto>
          ) : null}
        </Cartao>
      ) : null}
      {s?.disponivel ? (
        <Cartao style={{ padding: 16, gap: 12 }}>
          <View className="flex-row items-center justify-between gap-2">
            <Texto variante="corpoForte">Renova no SAP</Texto>
            {s.url_web ? (
              <Texto variante="legenda" tom="marca" onPress={() => void abrirNoPortal(s.url_web as string, 'Visão Renova')}>
                Abrir na Visão Renova
              </Texto>
            ) : null}
          </View>
          <Mini
            itens={[
              { rotulo: 'sem chamado', valor: s.sem_chamado, cor: s.sem_chamado ? COR_TOM.vermelho : undefined },
              { rotulo: 'sem chamado no mês', valor: s.sem_chamado_mes },
              { rotulo: 'com chamado no mês', valor: `${s.mes_com_chamado}/${s.mes_total}` },
            ]}
          />
          {s.recentes.map((x) => (
            <Cartao
              key={x.ordem}
              onPress={x.url_web ? () => void abrirNoPortal(x.url_web as string, `Ordem ${x.ordem}`) : undefined}
              style={{ padding: 12, flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: cores.superficie2 }}>
              <View className="flex-1 gap-0.5">
                <Texto variante="corpoForte" numberOfLines={1}>
                  Ordem {x.ordem}
                  {x.cliente ? ` · ${x.cliente}` : ''}
                </Texto>
                <Texto variante="legenda" tom="suave" numberOfLines={1}>
                  {x.data ? dataCurta(x.data) : 'sem data'}
                  {x.material ? ` · ${x.material}` : ''}
                  {x.valor !== null ? ` · ${x.valor.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}` : ''}
                </Texto>
              </View>
              <Selo texto="Sem chamado" cor={COR_TOM.vermelho} />
            </Cartao>
          ))}
          {!s.recentes.length ? (
            <Texto variante="legenda" tom="fraco">
              Nenhuma venda com Renova sem chamado na loja.
            </Texto>
          ) : null}
        </Cartao>
      ) : null}
    </View>
  );
}
