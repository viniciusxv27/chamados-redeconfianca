import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { abrirArquivo, Indicador, mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { ItensDaCompra } from '@/components/modulos/cartoes/itens';
import { Aviso, baixarPlanilha, Barra, CartaoDesenhado, dataBR, Folha, ROXO_CARTOES, rotuloMes, Secao } from '@/components/modulos/cartoes/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Icone, Pressionavel, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useAcaoCartoes, useExtratoCartao, useOpcoesCartoes } from '@/hooks/modulos/cartoes';
import { useCores } from '@/providers/tema';
import { cartoes, type Gasto } from '@/services/modulos/cartoes';
import { numero, reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/** Extrato do cartão (/cartoes/<id>/): gastos, comprovantes, números, histórico e as ações de quem cuida. */
export default function ExtratoCartao() {
  const { id: bruto } = useLocalSearchParams<{ id: string }>();
  const id = Number(bruto) || 0;
  const [periodo, setPeriodo] = useState<{ de?: string; ate?: string }>({});
  const { data, isPending, error, refetch, isRefetching } = useExtratoCartao(id, periodo);
  const [folha, setFolha] = useState<'' | 'ativo' | 'responsavel'>('');

  return (
    <TelaModulo
      titulo={data?.cartao.titulo ?? 'Cartão'}
      subtitulo={data ? `${data.cartao.bandeira_nome} · final ${data.cartao.last4}` : undefined}
      carregando={isPending}
      erro={error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      esqueleto="detalhe"
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal(`/cartoes/${id}/`, 'Extrato do cartão')} />}>
      {data ? (
        <>
          <CartaoDesenhado c={data.cartao} />
          <View className="gap-2">
            {data.cartao.ativo ? <Botao titulo="Lançar gasto" icone="add-circle-outline" onPress={() => router.push(`/modulo/cartoes/gasto?cartao=${id}` as Href)} /> : null}
            <View className="flex-row gap-2">
              <Botao titulo="Conciliar fatura" icone="git-compare-outline" variante="secundario" style={{ flex: 1 }} onPress={() => router.push(`/modulo/cartoes/conciliar?cartao=${id}` as Href)} />
              <Botao titulo="Exportar" icone="download-outline" variante="secundario" style={{ flex: 1 }} onPress={() => void baixarPlanilha(() => cartoes.linkExtrato(id, periodo), 'Extrato do cartão')} />
            </View>
            {data.pode_gerir ? (
              <View className="flex-row gap-2">
                <Botao
                  titulo={data.cartao.ativo ? 'Inativar' : 'Reativar'}
                  icone={data.cartao.ativo ? 'pause-circle-outline' : 'play-circle-outline'}
                  variante={data.cartao.ativo ? 'perigo' : 'secundario'}
                  tamanho="sm"
                  style={{ flex: 1 }}
                  onPress={() => setFolha('ativo')}
                />
                <Botao titulo="Trocar responsável" icone="swap-horizontal-outline" variante="fantasma" tamanho="sm" style={{ flex: 1 }} onPress={() => setFolha('responsavel')} />
              </View>
            ) : null}
          </View>

          <View className="flex-row flex-wrap gap-2">
            <Chip rotulo="Tudo" ativo={!periodo.de && !periodo.ate} onPress={() => setPeriodo({})} />
            {data.atalhos.map((a) => (
              <Chip key={a.rotulo} rotulo={a.rotulo} ativo={periodo.de === a.de && periodo.ate === a.ate} onPress={() => setPeriodo({ de: a.de, ate: a.ate })} />
            ))}
          </View>

          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Total" valor={reais(data.resumo.total)} detalhe={`${data.resumo.quantidade} gasto${data.resumo.quantidade === 1 ? '' : 's'}`} icone="wallet-outline" cor={ROXO_CARTOES} />
            <Indicador rotulo="Ticket médio" valor={reais(data.resumo.ticket_medio)} icone="stats-chart-outline" cor={ROXO_CARTOES} />
            <Indicador rotulo="Sem comprovante" valor={String(data.resumo.sem_comprovante)} icone="image-outline" cor={data.resumo.sem_comprovante ? estado.perigo : estado.sucesso} />
            <Indicador rotulo="Sem chamado" valor={String(data.resumo.sem_chamado)} icone="ticket-outline" cor={data.resumo.sem_chamado ? estado.alerta : estado.sucesso} />
          </View>

          {data.por_mes.length > 1 ? (
            <Secao titulo="Por mês">
              <Cartao style={{ padding: 16, gap: 12 }}>
                {data.por_mes.map((m) => (
                  <Barra key={m.mes} rotulo={rotuloMes(m.mes)} valor={m.total} fatia={m.altura} />
                ))}
              </Cartao>
            </Secao>
          ) : null}

          {data.por_categoria.length ? (
            <Secao titulo="Por categoria">
              <Cartao style={{ padding: 16, gap: 12 }}>
                {data.por_categoria.slice(0, 8).map((c) => (
                  <Barra key={c.categoria} rotulo={c.categoria} valor={c.total} fatia={c.fatia} detalhe={`${c.fatia}%`} />
                ))}
              </Cartao>
            </Secao>
          ) : null}

          <Secao titulo="Gastos">
            {data.cortado ? <Aviso texto="Mostrando os 300 lançamentos mais recentes. Escolha um período para ver o restante." /> : null}
            {data.gastos.length ? data.gastos.map((g) => <LinhaGasto key={g.id} g={g} />) : <EstadoVazio icone="receipt-outline" titulo="Nenhum gasto" texto="Nada lançado neste período." />}
          </Secao>

          {data.historico.length ? (
            <Secao titulo="Histórico do cartão">
              <Cartao style={{ padding: 16, gap: 12 }}>
                {data.historico.map((h) => (
                  <View key={h.id} className="gap-0.5">
                    <Texto variante="corpoForte">{h.evento_nome}</Texto>
                    <Texto variante="legenda" tom="suave">
                      {h.evento === 'RESPONSAVEL' ? `${h.anterior ?? '—'} → ${h.novo ?? '—'}` : h.evento === 'CRIADO' ? `Responsável: ${h.novo ?? '—'}` : ''}
                      {h.motivo ? `${h.evento === 'INATIVADO' || h.evento === 'REATIVADO' ? '' : ' · '}Motivo: ${h.motivo}` : ''}
                    </Texto>
                    <Texto variante="legenda" tom="fraco">
                      {dataHora(h.em)}
                      {h.por ? ` · por ${h.por}` : ''}
                    </Texto>
                  </View>
                ))}
              </Cartao>
            </Secao>
          ) : null}

          <FolhaAtivo aberta={folha === 'ativo'} id={id} ativo={data.cartao.ativo} aoFechar={() => setFolha('')} />
          <FolhaResponsavel aberta={folha === 'responsavel'} id={id} atual={data.cartao.responsavel?.id ?? 0} aoFechar={() => setFolha('')} />
        </>
      ) : null}
    </TelaModulo>
  );
}

function LinhaGasto({ g }: { g: Gasto }) {
  const cores = useCores();
  const [aberto, setAberto] = useState(false);
  // Separar depois de lançado (inclusive o que veio pelo WhatsApp): o chamado acompanha se ninguém editou o texto.
  const separar = useAcaoCartoes((fora: number[]) => cartoes.separarItens(g.id, fora));
  const marcar = (pos: number, dele: boolean) => {
    const fora = g.itens.map((i, n) => (n === pos ? !dele : i.mercadinho === false)).flatMap((f, n) => (f ? [n] : []));
    separar.mutate(fora, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  };
  const temComprovante = g.comprovantes.length > 0 || !!g.foto;
  return (
    <Cartao style={{ padding: 14, gap: 8 }}>
      <Pressionavel onPress={() => setAberto((a) => !a)} escala={0.99} accessibilityLabel={`${g.estabelecimento || g.descricao}, ${reais(g.valor)}`}>
        <View className="flex-row items-start gap-3">
          <View className="flex-1 gap-0.5">
            <Texto variante="corpoForte" numberOfLines={aberto ? undefined : 1}>
              {g.estabelecimento || g.descricao || 'Gasto'}
            </Texto>
            <Texto variante="legenda" tom="suave" numberOfLines={1}>
              {dataBR(g.data)}
              {g.categoria ? ` · ${g.categoria}` : ''}
              {g.parcelas > 1 ? ` · ${g.parcelas}x` : ''}
            </Texto>
          </View>
          <View style={{ alignItems: 'flex-end', gap: 4 }}>
            <Texto variante="corpoForte">{reais(g.valor)}</Texto>
            {temComprovante ? null : <Selo texto="Sem comprovante" cor={estado.perigo} />}
          </View>
        </View>
      </Pressionavel>
      {aberto ? (
        <View className="gap-2" style={{ borderTopWidth: 1, borderTopColor: cores.borda, paddingTop: 10 }}>
          {g.descricao ? <Texto variante="legenda">{g.descricao}</Texto> : null}
          <Texto variante="legenda" tom="suave">
            {g.parcelas_texto}
            {g.documento ? ` · CNPJ/CPF ${g.documento}` : ''}
            {g.mercadinho ? ' · Mercadinho de C$' : ''}
            {g.separacao ? ` (${reais(g.separacao.mercadinho)} do Mercadinho, ${reais(g.separacao.outros)} de outros itens)` : ''}
          </Texto>
          <Texto variante="legenda" tom="fraco">
            Lançado por {g.lancado_por ?? '—'} em {dataHora(g.criado_em)}
          </Texto>
          {g.comprovante_perdido ? <Aviso texto={`O comprovante não chegou ao portal: ${g.comprovante_perdido}.`} cor={estado.perigo} /> : null}
          {g.resgates?.length ? (
            <View className="gap-1">
              <Texto variante="rotulo" tom="suave">
                COMPRAS DO MERCADINHO ({g.resgates.length})
              </Texto>
              {g.resgates.map((r) => (
                <Texto key={r.id} variante="legenda">{`#${r.id} ${r.comprador}: ${r.premio} — C$ ${numero(r.confiancas, r.confiancas % 1 ? 2 : 0)} = ${reais(r.valor_reais)}`}</Texto>
              ))}
            </View>
          ) : null}
          {g.itens.length ? (
            <ItensDaCompra itens={g.itens} mercadinho={g.mercadinho} valor={g.valor} limite={g.pode_separar ? 60 : 15} aoMarcar={g.pode_separar ? marcar : undefined} ocupado={separar.isPending} />
          ) : null}
          <View className="flex-row flex-wrap gap-2">
            {g.comprovantes.map((c, n) => (
              <Botao key={c.id} titulo={g.comprovantes.length > 1 ? `Comprovante ${n + 1}` : 'Comprovante'} icone={c.pdf ? 'document-text-outline' : 'image-outline'} variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirArquivo(c.url, c.nome)} />
            ))}
            {g.foto ? <Botao titulo="Comprovante" icone="image-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirArquivo(g.foto!, 'comprovante')} /> : null}
            {g.chamado ? (
              <Botao titulo={`Chamado #${g.chamado.id}`} icone="ticket-outline" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => router.push({ pathname: '/chamado/[id]', params: { id: String(g.chamado!.id) } })} />
            ) : null}
          </View>
          {g.chamado ? (
            <View className="flex-row items-center gap-1.5">
              <Icone nome="information-circle-outline" tamanho={14} cor={cores.texto3} />
              <Texto variante="legenda" tom="fraco">
                Chamado {g.chamado.status_nome.toLowerCase()}
              </Texto>
            </View>
          ) : null}
        </View>
      ) : null}
    </Cartao>
  );
}

function FolhaAtivo({ aberta, id, ativo, aoFechar }: { aberta: boolean; id: number; ativo: boolean; aoFechar: () => void }) {
  const [motivo, setMotivo] = useState('');
  const acao = useAcaoCartoes((m: string) => cartoes.ativo(id, !ativo, m));
  return (
    <Folha aberta={aberta} titulo={ativo ? 'Inativar o cartão' : 'Reativar o cartão'} aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave">
        {ativo
          ? 'O cartão some da escolha do WhatsApp e não recebe gasto novo. Os gastos continuam no extrato.'
          : 'O cartão volta a aparecer para o responsável escolher no WhatsApp.'}
      </Texto>
      <Campo rotulo="Motivo (opcional)" value={motivo} onChangeText={setMotivo} multiline maxLength={300} />
      <Botao
        titulo={ativo ? 'Inativar' : 'Reativar'}
        variante={ativo ? 'perigo' : 'primario'}
        carregando={acao.isPending}
        onPress={() =>
          acao.mutate(motivo.trim(), {
            onSuccess: (r) => {
              setMotivo('');
              aoFechar();
              Alert.alert('Pronto', r.mensagem);
            },
            onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
          })
        }
      />
    </Folha>
  );
}

function FolhaResponsavel({ aberta, id, atual, aoFechar }: { aberta: boolean; id: number; atual: number; aoFechar: () => void }) {
  const opcoes = useOpcoesCartoes();
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [motivo, setMotivo] = useState('');
  const acao = useAcaoCartoes((a: { pessoa: number; motivo: string }) => cartoes.responsavel(id, a.pessoa, a.motivo));
  const itens = (opcoes.data?.pessoas ?? []).filter((p) => p.id !== atual).map((p) => ({ id: p.id, nome: p.nome, detalhe: p.setor ?? undefined }));
  return (
    <Folha aberta={aberta} titulo="Trocar o responsável" aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave">
        Os gastos já lançados continuam no cartão. O histórico guarda quem respondia por ele e quando mudou.
      </Texto>
      <Seletor rotulo="Novo responsável" placeholder="Escolha a pessoa" itens={itens} valor={pessoa} aoEscolher={setPessoa} carregando={opcoes.isPending} />
      <Campo rotulo="Motivo (opcional)" value={motivo} onChangeText={setMotivo} multiline maxLength={300} />
      <Botao
        titulo="Trocar responsável"
        desativado={!pessoa}
        carregando={acao.isPending}
        onPress={() =>
          pessoa &&
          acao.mutate(
            { pessoa, motivo: motivo.trim() },
            {
              onSuccess: (r) => {
                setPessoa(null);
                setMotivo('');
                aoFechar();
                Alert.alert('Pronto', r.mensagem);
              },
              onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
            },
          )
        }
      />
    </Folha>
  );
}
