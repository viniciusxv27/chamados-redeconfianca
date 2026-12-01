/**
 * Validação Base de Vendas × Esteira Vivo (o /fibras/validacao/ da web, só quem tem "Validação"):
 * as três bases, o último cruzamento com os indicadores, Cruzar (período e tolerância de data), Sincronizar a
 * Base do Vivo GO, o resultado venda a venda, as bases tratadas, a correspondência de lojas, limpar ajustes e
 * baixar as planilhas. O Cruzar usa o escopo padrão (todas as lojas mapeadas e etapas), como o da lista; escolher
 * lojas/etapas fica no portal.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { MaisNoPortal } from '@/components/chamados/folha';
import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { Atalho, Aviso, CampoDataBr, COR_FIBRAS, dataBr, Escolha, exportar, irPara, isoDeBr, Secao } from '@/components/modulos/fibras/pecas';
import { Botao, Cartao, Icone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useRecarregarFibras, useValidacao } from '@/hooks/modulos/fibras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { fibras } from '@/services/modulos/fibras';
import { numero } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

export default function ValidacaoFibras() {
  const cores = useCores();
  const est = useValidacao();
  const recarregar = useRecarregarFibras();
  const e = est.data;
  // Nasce com o período e a tolerância do último cruzamento (null = ainda não mexeu).
  const [iniDigitado, setIni] = useState<string | null>(null);
  const [fimDigitado, setFim] = useState<string | null>(null);
  const [janelaEscolhida, setJanela] = useState<'0' | '1' | null>(null);
  const ini = iniDigitado ?? dataBr(e?.escopo?.ini);
  const fim = fimDigitado ?? dataBr(e?.escopo?.fim);
  const janela = janelaEscolhida ?? (e?.escopo && !e.escopo.janela ? '0' : '1');
  const [ocupado, setOcupado] = useState<'' | 'cruzar' | 'sync' | 'limpar'>('');

  async function rodar(qual: 'cruzar' | 'sync' | 'limpar', fazer: () => Promise<{ mensagem: string }>, titulo: string) {
    setOcupado(qual);
    try {
      const r = await fazer();
      recarregar();
      Alert.alert(titulo, r.mensagem);
    } catch (err) {
      Alert.alert('Não deu certo', mensagemDoErro(err));
    } finally {
      setOcupado('');
    }
  }

  function cruzar() {
    const a = isoDeBr(ini);
    const b = isoDeBr(fim);
    if (!a || !b) {
      Alert.alert('Período', 'Informe o período (DD/MM/AAAA).');
      return;
    }
    Alert.alert('Cruzar Base × Esteira', `Sincroniza a Base do Vivo GO e cruza de ${ini} a ${fim}. Pode levar mais de um minuto.`, [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Cruzar', onPress: () => void rodar('cruzar', () => fibras.cruzar(a, b, Number(janela)), 'Cruzamento feito') },
    ]);
  }

  const k = e?.cruzamento?.kpis ?? {};

  return (
    <TelaModulo
      titulo="Validação"
      subtitulo="Base de Vendas × Esteira Vivo"
      esqueleto="painel"
      carregando={est.isPending}
      erro={est.isError && !e ? est.error : undefined}
      aoAtualizar={() => void est.refetch()}
      atualizando={est.isRefetching}>
      {e ? (
        <>
          {e.erro ? <Aviso texto={e.erro} icone="cloud-upload-outline" /> : null}

          <Secao titulo="Bases" icone="layers-outline" semCartao>
            {e.arquivos.map((a) => (
              <Cartao key={a.chave} onPress={() => irPara('/modulo/fibras/base', { tipo: a.chave })} acessibilidade={`Ver ${a.rotulo}`} style={{ padding: 14, gap: 4 }}>
                <View className="flex-row items-center gap-2">
                  <Icone nome={a.ok ? 'checkmark-circle' : 'alert-circle-outline'} tamanho={18} cor={a.ok ? estado.sucesso : estado.alerta} />
                  <Texto variante="corpoForte" className="flex-1">
                    {a.rotulo}
                  </Texto>
                  <Texto variante="legenda" tom="suave">
                    {`${numero(a.linhas)} linhas`}
                  </Texto>
                  <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
                </View>
                <Texto variante="legenda" tom="fraco">
                  {[a.nome, a.detalhe].filter(Boolean).join(' · ')}
                </Texto>
                {a.ausentes?.length ? (
                  <Texto variante="legenda" style={{ color: estado.alerta }}>
                    {`Colunas não encontradas: ${a.ausentes.join(', ')}`}
                  </Texto>
                ) : null}
              </Cartao>
            ))}
          </Secao>

          {e.cruzamento ? (
            <View className="gap-2">
              <Texto variante="rotulo" tom="fraco" className="px-1">
                {`Último cruzamento · ${dataHora(e.cruzamento.em)}${e.cruzamento.por ? ` · ${e.cruzamento.por}` : ''} · ${e.cruzamento.origem}`}
              </Texto>
              <View className="flex-row flex-wrap gap-3">
                <Indicador rotulo="Vendas cruzadas" valor={numero(k.pedidos ?? 0)} detalhe={`${dataBr(e.cruzamento.ini)} a ${dataBr(e.cruzamento.fim)}`} icone="git-compare-outline" cor={COR_FIBRAS} />
                <Indicador rotulo="Alta" valor={numero(k.alta ?? 0)} detalhe={`${numero(k.exato ?? 0)} protocolo exato`} icone="checkmark-circle-outline" cor={estado.sucesso} />
                <Indicador rotulo="Média / muito baixa" valor={`${numero(k.media ?? 0)} / ${numero(k.muito_baixa ?? 0)}`} icone="contrast-outline" cor={estado.alerta} />
                <Indicador rotulo="Manual" valor={numero(k.manual ?? 0)} icone="hand-left-outline" cor={COR_FIBRAS} />
                <Indicador rotulo="Não localizadas" valor={numero(k.nao_localizada ?? 0)} icone="close-circle-outline" cor={estado.perigo} />
                <Indicador rotulo="Não lançadas" valor={numero(k.nao_lancada ?? 0)} detalhe="na Esteira, sem venda" icone="document-outline" cor="#6B7280" />
                <Indicador rotulo="B2B" valor={numero(k.b2b ?? 0)} icone="business-outline" cor="#9333EA" />
                <Indicador rotulo="Endereço divergente" valor={numero(k.end_diverge ?? 0)} detalhe={`${numero(k.end_confere ?? 0)} conferem`} icone="location-outline" cor={estado.alerta} />
              </View>
            </View>
          ) : null}

          <Secao titulo="Cruzar" icone="git-compare-outline">
            <View className="flex-row gap-3">
              <View style={{ flex: 1 }}>
                <CampoDataBr rotulo="De" valor={ini} aoMudar={setIni} />
              </View>
              <View style={{ flex: 1 }}>
                <CampoDataBr rotulo="Até" valor={fim} aoMudar={setFim} />
              </View>
            </View>
            <Texto variante="legenda" tom="suave">
              Tolerância de data
            </Texto>
            <Escolha opcoes={[{ valor: '0', rotulo: 'Mesmo dia' }, { valor: '1', rotulo: '± 1 dia' }]} valor={janela} aoMudar={setJanela} />
            <Texto variante="legenda" tom="fraco">
              Escopo: todas as lojas com FILIAL e todas as etapas, como o botão Cruzar da lista. Para escolher lojas ou etapas, use o portal.
            </Texto>
            <Botao titulo="Cruzar" icone="git-compare-outline" carregando={ocupado === 'cruzar'} desativado={!!ocupado || !e.escopo} onPress={cruzar} />
            <Botao
              titulo="Sincronizar a Base (Vivo GO)"
              icone="sync-outline"
              variante="secundario"
              tamanho="sm"
              carregando={ocupado === 'sync'}
              desativado={!!ocupado}
              onPress={() => void rodar('sync', fibras.sincronizar, 'Base sincronizada')}
            />
          </Secao>

          <View className="flex-row flex-wrap gap-3">
            <Atalho icone="list-outline" titulo="Resultado" detalhe="Base de Vendas venda a venda" aoTocar={() => irPara('/modulo/fibras/resultado', { aba: 'go' })} />
            <Atalho icone="document-outline" cor="#6B7280" titulo="Não lançadas" detalhe="Na Esteira, sem venda" aoTocar={() => irPara('/modulo/fibras/resultado', { aba: 'nl' })} />
            <Atalho icone="storefront-outline" cor={estado.info} titulo="Lojas" detalhe={e.fora_go.length ? `${e.fora_go.length} ADABAS sem FILIAL` : 'FILIAL → ADABAS'} aoTocar={() => irPara('/modulo/fibras/lojas')} />
            <Atalho icone="cloud-upload-outline" cor={estado.sucesso} titulo="Importar Esteira" detalhe="ANALÍTICO ou Base FIXA" aoTocar={() => irPara('/modulo/fibras/importar')} />
          </View>

          <Secao titulo="Ajustes manuais" icone="hand-left-outline">
            <Texto variante="legenda" tom="suave">
              {`${numero(e.ajustes.manuais)} vínculo(s) à mão · ${numero(e.ajustes.rejeitados)} ORDEM(ns) rejeitada(s) · ${numero(e.ajustes.comentarios)} comentário(s)`}
            </Texto>
            <Botao
              titulo="Limpar todos os ajustes"
              icone="trash-outline"
              variante="perigo"
              tamanho="sm"
              carregando={ocupado === 'limpar'}
              desativado={!!ocupado || !(e.ajustes.manuais || e.ajustes.rejeitados || e.ajustes.comentarios)}
              onPress={() =>
                Alert.alert('Limpar todos os ajustes?', 'Tira os vínculos à mão, as ORDENS rejeitadas e os comentários de todas as vendas e recruza.', [
                  { text: 'Voltar', style: 'cancel' },
                  { text: 'Limpar', style: 'destructive', onPress: () => void rodar('limpar', fibras.limparAjustes, 'Ajustes removidos') },
                ])
              }
            />
          </Secao>

          <Secao titulo="Baixar" icone="download-outline" semCartao>
            <View className="flex-row flex-wrap gap-2">
              <Botao titulo="Resultado (Excel)" icone="download-outline" tamanho="sm" variante="secundario" desativado={!e.cruzamento} onPress={() => void exportar({ tipo: 'validacao', o: 'resultado' }, 'Validação de Fibras')} />
              <Botao titulo="Base de Vendas" tamanho="sm" variante="secundario" onPress={() => void exportar({ tipo: 'validacao', o: 'go' })} />
              <Botao titulo="Esteira" tamanho="sm" variante="secundario" onPress={() => void exportar({ tipo: 'validacao', o: 'an' })} />
              <Botao titulo="Dados Lojas" tamanho="sm" variante="secundario" onPress={() => void exportar({ tipo: 'validacao', o: 'lj' })} />
            </View>
          </Secao>

          <MaisNoPortal itens={[{ rotulo: 'Escopo completo (lojas e etapas) no portal', caminho: '/fibras/validacao/', icone: 'options-outline' }]} />
        </>
      ) : null}
    </TelaModulo>
  );
}
