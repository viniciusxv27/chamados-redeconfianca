import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import {
  avisarResultado,
  CampoData,
  CampoValor,
  COR_PAGAR,
  COR_RECEBER,
  dataBR,
  fimDoMes,
  Folha,
  FolhaTexto,
  isoDaData,
  mesDe,
  numeroDoTexto,
  rotuloMes,
} from '@/components/modulos/financeiro/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Segmentado, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAcaoFinanceiro, useBancos, useExtrato } from '@/hooks/modulos/financeiro';
import { type CorpoForm, financeiro, type Movimento } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { abrirNoPortal } from '@/utils/links';

/** Extrato da conta no portal (/financeiro/bancos/<id>/): saldo corrente, avulso, transferência e estorno. */
export default function ExtratoConta() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const [escolhido, setMes] = useState<string | null>(null);
  const [estornados, setEstornados] = useState(false);
  // Sem mês escolhido, o servidor manda o mês corrente (views_banco.py:119).
  const filtro = useMemo(
    () => ({ ...(escolhido ? { de: `${escolhido}-01`, ate: fimDoMes(escolhido) } : {}), estornados: estornados ? '1' : undefined }),
    [escolhido, estornados],
  );
  const consulta = useExtrato(numero, filtro);
  const d = consulta.data;
  const mes = escolhido ?? d?.de.slice(0, 7) ?? null;
  const [folha, setFolha] = useState<'avulso' | 'transferir' | 'saldo' | Movimento | null>(null);
  const estornar = useAcaoFinanceiro(({ mov, motivo }: { mov: number; motivo: string }) => financeiro.estornarMovimento(mov, motivo));

  return (
    <TelaModulo
      titulo={d?.conta.nome ?? 'Conta'}
      subtitulo={d ? `Saldo hoje ${reais(d.conta.saldo)}` : undefined}
      carregando={consulta.isPending}
      erro={consulta.error}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}
      direita={<BotaoIcone icone="git-compare-outline" rotulo="Conciliação no portal" onPress={() => void abrirNoPortal('/financeiro/conciliacao/', 'Conciliação bancária')} />}>
      {d && mes ? (
        <>
          <View className="flex-row items-center justify-between">
            <BotaoIcone icone="chevron-back" rotulo="Mês anterior" onPress={() => setMes(mesDe(`${mes}-01`, -1))} />
            <Texto variante="titulo3">{rotuloMes(mes)}</Texto>
            <BotaoIcone icone="chevron-forward" rotulo="Próximo mês" onPress={() => setMes(mesDe(`${mes}-01`, 1))} />
          </View>
          <Cartao style={{ padding: 14, gap: 6 }}>
            <Linha rotulo="Saldo anterior" valor={reais(d.saldo_anterior)} />
            <Linha rotulo="Entradas" valor={reais(d.entradas)} cor={COR_RECEBER} />
            <Linha rotulo="Saídas" valor={reais(d.saidas)} cor={COR_PAGAR} />
            <Linha rotulo="Saldo no fim do período" valor={reais(d.saldo_final)} forte />
          </Cartao>
          {d.pode_lancar ? (
            <View className="flex-row gap-2">
              <Botao titulo="Lançamento avulso" icone="add" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setFolha('avulso')} />
              <Botao titulo="Transferir" icone="swap-horizontal" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setFolha('transferir')} />
              <Botao titulo="Ajustar saldo" icone="create-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setFolha('saldo')} />
            </View>
          ) : null}
          {d.conta.ajuste_manual ? (
            <Cartao style={{ padding: 12, gap: 2, backgroundColor: 'rgba(139, 92, 246, 0.10)' }}>
              <Texto variante="corpoForte" style={{ color: '#8B5CF6' }}>
                Ajustado à mão
              </Texto>
              <Texto variante="legenda" tom="suave">
                {[`Em ${dataBR(d.conta.ajuste_manual.data)}`, d.conta.ajuste_manual.por ? `por ${d.conta.ajuste_manual.por}` : null, `diferença ${reais(d.conta.ajuste_manual.valor)}`]
                  .filter(Boolean)
                  .join(' · ')}
              </Texto>
            </Cartao>
          ) : null}
          <Chip rotulo="Mostrar estornados" ativo={estornados} onPress={() => setEstornados((v) => !v)} />
          {d.movimentos.length ? (
            <View className="gap-3">
              {d.movimentos.map((m) => (
                <Cartao
                  key={m.id}
                  onPress={m.titulo_id ? () => router.push(`/modulo/financeiro/titulo/${m.titulo_id}` as Href) : undefined}
                  style={{ padding: 14, gap: 6, opacity: m.estornado ? 0.6 : 1 }}>
                  <View className="flex-row items-start justify-between gap-3">
                    <View className="flex-1 gap-0.5">
                      <Texto variante="corpoForte" numberOfLines={2} style={m.estornado ? { textDecorationLine: 'line-through' } : undefined}>
                        {m.descricao}
                      </Texto>
                      <Texto variante="legenda" tom="fraco">
                        {[dataBR(m.data), m.origem_nome, m.plano].filter(Boolean).join(' · ')}
                      </Texto>
                    </View>
                    <View className="items-end">
                      <Texto variante="corpoForte" style={{ color: m.valor < 0 ? COR_PAGAR : COR_RECEBER }}>
                        {reais(m.valor)}
                      </Texto>
                      <Texto variante="legenda" tom="fraco">{`saldo ${reais(m.saldo)}`}</Texto>
                    </View>
                  </View>
                  <View className="flex-row items-center gap-2">
                    {m.conciliado ? <Selo texto="Conciliado" cor="#27AE60" /> : null}
                    {m.origem === 'SALDO' && !m.estornado ? <Selo texto="Ajuste manual" cor="#8B5CF6" /> : null}
                    {m.estornado ? <Selo texto="Estornado" cor="#9CA3AF" /> : null}
                    {d.pode_lancar && m.estornavel ? (
                      <Texto variante="legenda" tom="perigo" onPress={() => setFolha(m)}>
                        Estornar
                      </Texto>
                    ) : null}
                  </View>
                </Cartao>
              ))}
            </View>
          ) : (
            <EstadoVazio icone="receipt-outline" titulo="Sem movimento no mês" />
          )}
          <FolhaAvulso aberta={folha === 'avulso'} conta={numero} hoje={d.ate} aoFechar={() => setFolha(null)} />
          <FolhaSaldo aberta={folha === 'saldo'} conta={numero} saldoHoje={d.conta.saldo ?? 0} hoje={d.ate} aoFechar={() => setFolha(null)} />
          <FolhaTransferir aberta={folha === 'transferir'} conta={numero} destinos={d.destinos} hoje={d.ate} aoFechar={() => setFolha(null)} />
          <FolhaTexto
            aberta={typeof folha === 'object' && folha != null}
            titulo="Estornar o lançamento"
            rotulo="Motivo"
            explicacao={typeof folha === 'object' && folha ? `${folha.descricao} · ${reais(folha.valor)}. Transferência estorna os dois lados.` : undefined}
            botao="Estornar"
            perigo
            carregando={estornar.isPending}
            aoFechar={() => setFolha(null)}
            aoConfirmar={(motivo) =>
              typeof folha === 'object' && folha ? void avisarResultado(estornar.mutateAsync({ mov: folha.id, motivo }), () => setFolha(null)) : undefined
            }
          />
        </>
      ) : null}
    </TelaModulo>
  );
}

function Linha({ rotulo, valor, cor, forte }: { rotulo: string; valor: string; cor?: string; forte?: boolean }) {
  return (
    <View className="flex-row justify-between">
      <Texto variante="legenda" tom="suave">
        {rotulo}
      </Texto>
      <Texto variante={forte ? 'corpoForte' : 'legenda'} style={cor ? { color: cor } : undefined}>
        {valor}
      </Texto>
    </View>
  );
}

function FolhaAvulso({ aberta, conta, hoje, aoFechar }: { aberta: boolean; conta: number; hoje: string; aoFechar: () => void }) {
  const bancos = useBancos();
  const [sentido, setSentido] = useState<'saida' | 'entrada'>('saida');
  const [dia, setDia] = useState(dataBR(hoje));
  const [valor, setValor] = useState('');
  const [descricao, setDescricao] = useState('');
  const [plano, setPlano] = useState<number | null>(null);
  const acao = useAcaoFinanceiro((corpo: CorpoForm) => financeiro.avulso(conta, corpo));
  const ok = isoDaData(dia) && numeroDoTexto(valor) > 0 && descricao.trim();
  return (
    <Folha aberta={aberta} titulo="Lançamento avulso" aoFechar={aoFechar}>
      <Segmentado
        opcoes={[
          { valor: 'saida', rotulo: 'Saída (tarifa…)' },
          { valor: 'entrada', rotulo: 'Entrada' },
        ]}
        valor={sentido}
        aoMudar={setSentido}
      />
      <CampoData rotulo="Data" valor={dia} aoMudar={setDia} />
      <CampoValor rotulo="Valor" valor={valor} aoMudar={setValor} />
      <Campo rotulo="Descrição" value={descricao} onChangeText={setDescricao} maxLength={200} />
      <Seletor rotulo="Plano de contas" placeholder="Opcional" itens={bancos.data?.planos ?? []} valor={plano} aoEscolher={setPlano} />
      <Botao
        titulo="Lançar"
        desativado={!ok}
        carregando={acao.isPending}
        onPress={() =>
          void avisarResultado(acao.mutateAsync({ sentido, data: isoDaData(dia), valor, descricao: descricao.trim(), plano: plano ?? '' }), () => {
            setValor('');
            setDescricao('');
            aoFechar();
          })
        }
      />
    </Folha>
  );
}

/**
 * "Ajustar saldo" (views_banco.conta_ajustar_saldo): o saldo correto no fim do dia escolhido; a diferença entra como
 * "Ajuste manual de saldo" (estornável) e a conta fica sinalizada. Saldo negativo: comece com "-".
 */
function FolhaSaldo({ aberta, conta, saldoHoje, hoje, aoFechar }: { aberta: boolean; conta: number; saldoHoje: number; hoje: string; aoFechar: () => void }) {
  const [dia, setDia] = useState(dataBR(hoje));
  const [saldo, setSaldo] = useState('');
  const [negativo, setNegativo] = useState(false);
  const [motivo, setMotivo] = useState('');
  const acao = useAcaoFinanceiro((corpo: CorpoForm) => financeiro.ajustarSaldo(conta, corpo));
  const ok = isoDaData(dia) && saldo.trim() !== '' && !Number.isNaN(numeroDoTexto(saldo));
  return (
    <Folha aberta={aberta} titulo="Ajustar saldo" aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave">
        {`Saldo de hoje no portal: ${reais(saldoHoje)}. Informe o saldo correto e a data: a diferença entra como "Ajuste manual de saldo" e a conta fica sinalizada.`}
      </Texto>
      <Segmentado
        opcoes={[
          { valor: 'positivo', rotulo: 'Saldo positivo' },
          { valor: 'negativo', rotulo: 'Negativo' },
        ]}
        valor={negativo ? 'negativo' : 'positivo'}
        aoMudar={(v) => setNegativo(v === 'negativo')}
      />
      <CampoValor rotulo="Saldo correto" valor={saldo} aoMudar={setSaldo} />
      <CampoData rotulo="Saldo no fim do dia" valor={dia} aoMudar={setDia} />
      <Campo rotulo="Motivo" placeholder="Opcional" value={motivo} onChangeText={setMotivo} maxLength={150} />
      <Botao
        titulo="Ajustar saldo"
        desativado={!ok}
        carregando={acao.isPending}
        onPress={() =>
          void avisarResultado(acao.mutateAsync({ saldo: `${negativo ? '-' : ''}${saldo.trim()}`, data: isoDaData(dia), motivo: motivo.trim() }), () => {
            setSaldo('');
            setMotivo('');
            aoFechar();
          })
        }
      />
    </Folha>
  );
}

function FolhaTransferir({ aberta, conta, destinos, hoje, aoFechar }: { aberta: boolean; conta: number; destinos: { id: number; nome: string }[]; hoje: string; aoFechar: () => void }) {
  const [destino, setDestino] = useState<number | null>(null);
  const [dia, setDia] = useState(dataBR(hoje));
  const [valor, setValor] = useState('');
  const [descricao, setDescricao] = useState('');
  const acao = useAcaoFinanceiro((corpo: CorpoForm) => financeiro.transferir(conta, corpo));
  const ok = destino && isoDaData(dia) && numeroDoTexto(valor) > 0;
  return (
    <Folha aberta={aberta} titulo="Transferir para outra conta" aoFechar={aoFechar}>
      <Seletor rotulo="Conta de destino" placeholder="Escolha a conta" itens={destinos} valor={destino} aoEscolher={setDestino} />
      <CampoData rotulo="Data" valor={dia} aoMudar={setDia} />
      <CampoValor rotulo="Valor" valor={valor} aoMudar={setValor} />
      <Campo rotulo="Descrição" placeholder="Opcional" value={descricao} onChangeText={setDescricao} maxLength={200} />
      <Botao
        titulo="Transferir"
        desativado={!ok}
        carregando={acao.isPending}
        onPress={() =>
          void avisarResultado(acao.mutateAsync({ destino: destino!, data: isoDaData(dia), valor, descricao: descricao.trim() }), () => {
            setValor('');
            aoFechar();
          })
        }
      />
    </Folha>
  );
}
