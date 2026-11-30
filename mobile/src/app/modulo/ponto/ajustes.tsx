/**
 * Ajustes de ponto do setor responsável (/ponto/ajustes/ do portal): aprovar (grava na Sólides),
 * recusar com motivo, tentar de novo o que a Sólides recusou e editar direto o ponto de qualquer
 * pessoa vinculada. A trava é a da web (ajustes.e_responsavel): o servidor devolve 403 a quem não é.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { FolhaAjusteSolides, LinhaPedido } from '@/components/modulos/ponto/ajuste-solides';
import { CampoData, dataDoIso, isoDaData } from '@/components/modulos/ponto/campos';
import { Folha } from '@/components/modulos/ponto/folha';
import { Batidas, Faixa, isoDoDia } from '@/components/modulos/ponto/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { Botao, Campo, Cartao, Entrada, EstadoVazio, Segmentado, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useBatidasDoDia, useDecidirAjuste, usePainelAjustes } from '@/hooks/modulos/ponto';
import { mensagemDoErro } from '@/services/api';
import type { PedidoAjuste } from '@/services/modulos/ponto';

type Aba = 'pendentes' | 'historico' | 'editar';

export default function AjustesDoSetor() {
  const { data, isPending, isError, error, refetch, isRefetching } = usePainelAjustes();
  const decidir = useDecidirAjuste();
  const [aba, setAba] = useState<Aba>('pendentes');
  const [recusar, setRecusar] = useState<PedidoAjuste | null>(null);
  const [resposta, setResposta] = useState('');
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [dia, setDia] = useState(dataDoIso(isoDoDia(new Date())));
  const [editando, setEditando] = useState(false);
  const isoDia = isoDaData(dia);
  const batidas = useBatidasDoDia(aba === 'editar' ? pessoa : null, isoDia);

  function aprovar(p: PedidoAjuste) {
    Alert.alert('Aprovar e gravar na Sólides?', `${p.pessoa?.nome ?? ''}: ${p.tipo_nome.toLowerCase()} (${p.resumo}).`, [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Aprovar',
        onPress: () =>
          decidir.mutate(
            { id: p.id, acao: 'aprovar' },
            {
              onSuccess: (r) => Alert.alert(r.ok ? 'Ajuste gravado na Sólides' : 'A Sólides recusou', r.mensagem ?? r.erro ?? ''),
              onError: (e) => Alert.alert('Não deu para aprovar', mensagemDoErro(e)),
            },
          ),
      },
    ]);
  }

  function confirmarRecusa() {
    if (!recusar) return;
    decidir.mutate(
      { id: recusar.id, acao: 'recusar', resposta },
      {
        onSuccess: () => {
          setRecusar(null);
          setResposta('');
        },
        onError: (e) => Alert.alert('Não deu para recusar', mensagemDoErro(e)),
      },
    );
  }

  const nomePessoa = data?.pessoas.find((p) => p.id === pessoa)?.nome;

  return (
    <TelaModulo
      titulo="Ajustes de ponto"
      subtitulo={data?.setor ? `Setor responsável: ${data.setor}` : 'Setor responsável'}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {data ? (
        <>
          <Segmentado
            opcoes={[
              { valor: 'pendentes', rotulo: `Aguardando${data.pendentes.length ? ` (${data.pendentes.length})` : ''}` },
              { valor: 'historico', rotulo: 'Histórico' },
              { valor: 'editar', rotulo: 'Editar ponto' },
            ]}
            valor={aba}
            aoMudar={setAba}
          />

          {aba === 'pendentes' ? (
            data.pendentes.length ? (
              data.pendentes.map((p, i) => (
                <Entrada key={p.id} indice={i < 8 ? i : 0}>
                  <Cartao style={{ padding: 16 }}>
                    <LinhaPedido
                      pedido={p}
                      mostrarPessoa
                      acoes={
                        <View className="flex-row gap-2 pt-1">
                          <Botao
                            titulo={p.status === 'ERRO' ? 'Tentar de novo' : 'Aprovar'}
                            icone="checkmark"
                            tamanho="sm"
                            larguraTotal={false}
                            carregando={decidir.isPending && decidir.variables?.id === p.id && decidir.variables.acao === 'aprovar'}
                            onPress={() => aprovar(p)}
                          />
                          <Botao titulo="Recusar" icone="close" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setRecusar(p)} />
                        </View>
                      }
                    />
                  </Cartao>
                </Entrada>
              ))
            ) : (
              <EstadoVazio icone="checkmark-done-outline" titulo="Nada aguardando" texto="Os pedidos de ajuste aparecem aqui." />
            )
          ) : null}

          {aba === 'historico' ? (
            data.historico.length ? (
              data.historico.map((p) => (
                <Cartao key={p.id} style={{ padding: 16 }}>
                  <LinhaPedido pedido={p} mostrarPessoa />
                </Cartao>
              ))
            ) : (
              <EstadoVazio icone="time-outline" titulo="Sem histórico ainda" />
            )
          ) : null}

          {aba === 'editar' ? (
            <Cartao style={{ padding: 16, gap: 14 }}>
              <Texto variante="legenda" tom="suave">
                Edição direta: o ajuste vai para a Sólides na hora, sem passar por aprovação.
              </Texto>
              <Seletor rotulo="Pessoa" placeholder="Escolha quem" itens={data.pessoas.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.detalhe ?? undefined }))} valor={pessoa} aoEscolher={setPessoa} />
              <CampoData rotulo="Dia" valor={dia} aoMudar={setDia} />
              {pessoa && isoDia ? (
                batidas.isPending ? (
                  <Texto variante="legenda" tom="fraco">
                    Buscando as batidas na Sólides…
                  </Texto>
                ) : batidas.isError ? (
                  <Faixa icone="alert-circle-outline" texto={mensagemDoErro(batidas.error)} cor={estado.perigo} />
                ) : (
                  <Batidas eventos={batidas.data?.eventos ?? []} vazio="Sem batidas neste dia." />
                )
              ) : null}
              <Botao titulo="Editar este dia" icone="create-outline" desativado={!pessoa || !isoDia || batidas.isPending} onPress={() => setEditando(true)} />
            </Cartao>
          ) : null}

          <Folha aberta={!!recusar} titulo="Recusar o pedido" aoFechar={() => setRecusar(null)}>
            <Texto variante="legenda" tom="suave">
              {recusar ? `${recusar.pessoa?.nome ?? ''}: ${recusar.tipo_nome.toLowerCase()} (${recusar.resumo}). A pessoa recebe o motivo.` : ''}
            </Texto>
            <Campo rotulo="Motivo da recusa" value={resposta} onChangeText={setResposta} multiline maxLength={1000} />
            <Botao titulo="Recusar" variante="perigo" icone="close" carregando={decidir.isPending} desativado={!resposta.trim()} onPress={confirmarRecusa} />
          </Folha>

          {editando && pessoa && isoDia ? (
            <FolhaAjusteSolides
              aberta
              direto
              usuarioId={pessoa}
              nome={nomePessoa}
              dia={isoDia}
              eventos={batidas.data?.eventos ?? []}
              justificativas={data.justificativas}
              tipos={data.tipos}
              aoFechar={() => setEditando(false)}
              aoConcluir={(msg) => {
                Alert.alert('Ajuste de ponto', msg);
                void batidas.refetch();
                void refetch();
              }}
            />
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
