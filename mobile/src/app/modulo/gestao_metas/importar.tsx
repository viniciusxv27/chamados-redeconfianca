/**
 * Importar dados (/gestao-metas/importar/) no celular: as bases do Vivo GO (uma ou mais), a busca
 * no banco de vendas, o arquivo de metas da Vivo e a planilha antiga. Nada é gravado direto: cada
 * envio vira uma prévia (a mesma view do portal) que se confere antes de gravar.
 */
import * as DocumentPicker from 'expo-document-picker';
import { type Href, router } from 'expo-router';
import { type ReactNode, useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { Interruptor } from '@/components/modulos/agenda/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { Aviso, CartaoImportacao, mesValido } from '@/components/modulos/gestao_metas/gestao';
import { Botao, Campo, Cartao, Chip, Icone, type NomeIcone, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { marca } from '@/constants/theme';
import { useImportar, useTelaImportar } from '@/hooks/modulos/gestao_metas';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { ArquivoEscolhido, PedidoImportacao } from '@/services/modulos/gestao_metas';
import { comAlfa, tamanhoArquivo } from '@/utils/formatar';

const PLANILHAS = ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'application/vnd.ms-excel', 'application/octet-stream'];
const BASES = [...PLANILHAS, 'text/csv', 'text/comma-separated-values', 'text/plain'];

async function escolher(tipos: string[], varios: boolean): Promise<ArquivoEscolhido[]> {
  const r = await DocumentPicker.getDocumentAsync({ type: tipos, multiple: varios, copyToCacheDirectory: true });
  if (r.canceled) return [];
  return r.assets.map((a) => ({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/octet-stream', tamanho: a.size }));
}

function Secao({ icone, titulo, texto, children }: { icone: NomeIcone; titulo: string; texto: string; children: ReactNode }) {
  return (
    <Cartao style={{ padding: 16, gap: 12 }}>
      <View className="flex-row items-center gap-2.5">
        <View style={{ width: 34, height: 34, borderRadius: 10, backgroundColor: comAlfa(marca[500], 0.12), alignItems: 'center', justifyContent: 'center' }}>
          <Icone nome={icone} tamanho={17} cor={marca[500]} />
        </View>
        <Texto variante="titulo3" className="flex-1">
          {titulo}
        </Texto>
      </View>
      <Texto variante="legenda" tom="suave">
        {texto}
      </Texto>
      {children}
    </Cartao>
  );
}

function ListaArquivos({ arquivos, aoTirar }: { arquivos: ArquivoEscolhido[]; aoTirar: (i: number) => void }) {
  const cores = useCores();
  if (!arquivos.length) return null;
  return (
    <View className="gap-1.5">
      {arquivos.map((a, i) => (
        <View key={`${a.uri}-${i}`} className="flex-row items-center gap-2" style={{ padding: 10, borderRadius: 10, backgroundColor: cores.superficie2 }}>
          <Icone nome="document-attach-outline" tamanho={16} cor={marca[500]} />
          <Texto variante="legenda" className="flex-1" numberOfLines={1}>
            {a.nome}
            {a.tamanho ? ` · ${tamanhoArquivo(a.tamanho)}` : ''}
          </Texto>
          <Chip rotulo="Tirar" ativo={false} onPress={() => aoTirar(i)} />
        </View>
      ))}
    </View>
  );
}

export default function ImportarMetas() {
  const [competencia, setCompetencia] = useState('');
  const { data, isPending, error, refetch, isRefetching } = useTelaImportar(competencia);
  const importar = useImportar();
  const editor = !!data?.pode_editar;

  const [bases, setBases] = useState<ArquivoEscolhido[]>([]);
  const [substBases, setSubstBases] = useState(true);
  const [meses, setMeses] = useState<Set<string> | null>(null);
  const [outros, setOutros] = useState(false);
  const [substBanco, setSubstBanco] = useState(true);
  const [vivo, setVivo] = useState<ArquivoEscolhido | null>(null);
  const [compVivo, setCompVivo] = useState<number | null>(null);
  const [planilha, setPlanilha] = useState<ArquivoEscolhido | null>(null);
  const [mesPlanilha, setMesPlanilha] = useState('');
  const [substPlanilha, setSubstPlanilha] = useState(false);
  const [enviando, setEnviando] = useState<string | null>(null);

  // Como no portal: os meses da competência que ainda não têm realizado já vêm marcados.
  const marcados = meses ?? new Set((data?.meses_banco ?? []).filter((m) => !m.tem).map((m) => m.codigo));
  const compVivoEscolhida = compVivo ?? data?.competencia_id ?? null;

  function alternarMes(codigo: string) {
    const novo = new Set(marcados);
    if (novo.has(codigo)) novo.delete(codigo);
    else novo.add(codigo);
    setMeses(novo);
  }

  function enviar(chave: string, pedido: PedidoImportacao) {
    setEnviando(chave);
    importar.mutate(pedido, {
      onSuccess: (r) => {
        setEnviando(null);
        if (chave === 'base') setBases([]);
        if (chave === 'meta_vivo') setVivo(null);
        if (chave === 'planilha') setPlanilha(null);
        router.push({ pathname: '/modulo/gestao_metas/importacao/[id]', params: { id: String(r.id) } } as unknown as Href);
      },
      onError: (e) => (setEnviando(null), Alert.alert('Não deu certo', mensagemDoErro(e))),
    });
  }

  return (
    <TelaModulo titulo="Importar dados" subtitulo="Cada envio vira uma prévia para conferir antes de gravar" carregando={isPending && !data} erro={data ? undefined : error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data ? (
        <>
          {!editor ? <Aviso texto="Seu acesso é de visualização: você vê as importações, mas não sobe arquivos." icone="eye-outline" /> : null}

          {data.competencias.length ? (
            <View className="gap-1.5">
              <Texto variante="legenda" tom="suave">
                Competência de referência (os meses do banco e a meta da Vivo)
              </Texto>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginHorizontal: -20 }} contentContainerStyle={{ paddingHorizontal: 20, gap: 8 }}>
                {data.competencias.map((c) => (
                  <Chip key={c.codigo} rotulo={`${c.rotulo}${c.fechada ? ' (fechada)' : ''}`} ativo={data.competencia === c.codigo} onPress={() => (setCompetencia(c.codigo), setMeses(null), setCompVivo(null))} />
                ))}
              </ScrollView>
            </View>
          ) : null}

          <Secao icone="receipt-outline" titulo="Bases de serviços e de produtos" texto="As bases do Vivo GO (xlsx ou csv). Pode mandar as duas juntas. O realizado é somado por loja, mês e pilar — serviços ativos e confirmados pela Receita; Fixa também em quantidade (Alta TV; Alta Banda Larga + Portabilidade Fixa).">
            <ListaArquivos arquivos={bases} aoTirar={(i) => setBases(bases.filter((_, j) => j !== i))} />
            <Botao titulo={bases.length ? 'Escolher mais arquivos' : 'Escolher arquivos'} variante="secundario" icone="folder-open-outline" desativado={!editor} onPress={() => void escolher(BASES, true).then((a) => a.length && setBases([...bases, ...a]))} />
            <Interruptor rotulo="Substituir o já gravado" ajuda="Grava por cima do realizado dos meses do arquivo." valor={substBases} aoMudar={setSubstBases} desativado={!editor} />
            <Botao titulo="Ler e conferir" icone="search-outline" desativado={!editor || !bases.length || (!!enviando && enviando !== 'base')} carregando={enviando === 'base'} onPress={() => enviar('base', { tipo: 'base', arquivos: bases, substituir: substBases })} />
          </Secao>

          <Secao icone="server-outline" titulo="Buscar realizado do banco de vendas" texto={`Lê direto o banco do Vivo GO (só leitura), com as mesmas regras das bases.${data.competencia ? ' Os meses que a competência usa:' : ''}`}>
            <View className="flex-row flex-wrap gap-2">
              {data.meses_banco.map((m) => (
                <Chip key={m.codigo} rotulo={`${marcados.has(m.codigo) ? '✓ ' : ''}${m.rotulo}${m.tem ? ' · já tem' : ''}`} ativo={marcados.has(m.codigo)} onPress={() => alternarMes(m.codigo)} />
              ))}
            </View>
            <Chip rotulo={outros ? 'Esconder outros meses' : 'Outros meses'} ativo={false} onPress={() => setOutros(!outros)} />
            {outros ? (
              <View className="flex-row flex-wrap gap-2">
                {data.outros_meses
                  .filter((m) => !data.meses_banco.some((b) => b.codigo === m.codigo))
                  .map((m) => (
                    <Chip key={m.codigo} rotulo={`${marcados.has(m.codigo) ? '✓ ' : ''}${m.rotulo}`} ativo={marcados.has(m.codigo)} onPress={() => alternarMes(m.codigo)} />
                  ))}
              </View>
            ) : null}
            <Interruptor rotulo="Substituir o já gravado" valor={substBanco} aoMudar={setSubstBanco} desativado={!editor} />
            <Botao
              titulo={enviando === 'banco' ? 'Buscando… (alguns segundos por mês)' : 'Buscar e conferir'}
              icone="download-outline"
              desativado={!editor || !marcados.size || (!!enviando && enviando !== 'banco')}
              carregando={enviando === 'banco'}
              onPress={() => (marcados.size > 13 ? Alert.alert('Muitos meses', 'No máximo 13 meses por vez.') : enviar('banco', { tipo: 'banco', meses: [...marcados].sort(), substituir: substBanco }))}
            />
          </Secao>

          <Secao icone="flag-outline" titulo="Arquivo de metas da Vivo" texto={'O arquivo "Metas Revenda" da Vivo: uma aba por pilar, a loja pelo CREDENC (o código ADABAS da loja). Também aceita uma coluna por pilar ou PDV / Pilar / Meta.'}>
            <Seletor
              rotulo="Competência"
              placeholder={data.competencias.length ? 'Escolha a competência' : 'Abra uma competência antes'}
              itens={data.competencias.map((c) => ({ id: c.id, nome: c.rotulo, detalhe: c.fechada ? 'fechada' : undefined }))}
              valor={compVivoEscolhida}
              aoEscolher={setCompVivo}
              desativado={!editor}
            />
            <ListaArquivos arquivos={vivo ? [vivo] : []} aoTirar={() => setVivo(null)} />
            <Botao titulo={vivo ? 'Trocar arquivo' : 'Escolher arquivo (.xlsx)'} variante="secundario" icone="folder-open-outline" desativado={!editor} onPress={() => void escolher(PLANILHAS, false).then((a) => a[0] && setVivo(a[0]))} />
            <Botao
              titulo="Ler e conferir"
              icone="search-outline"
              desativado={!editor || !vivo || !compVivoEscolhida || (!!enviando && enviando !== 'meta_vivo')}
              carregando={enviando === 'meta_vivo'}
              onPress={() => vivo && compVivoEscolhida && enviar('meta_vivo', { tipo: 'meta_vivo', arquivo: vivo, competencia_id: compVivoEscolhida })}
            />
          </Secao>

          <Secao icone="time-outline" titulo="Planilha antiga de metas" texto={'O arquivo "METAS <mês>" montado à mão (uma aba por pilar). Traz as lojas, todo o realizado, a meta Vivo, a meta do mês anterior (vira a competência anterior, fechada) e as metas digitadas.'}>
            <ListaArquivos arquivos={planilha ? [planilha] : []} aoTirar={() => setPlanilha(null)} />
            <Botao titulo={planilha ? 'Trocar planilha' : 'Escolher planilha (.xlsx)'} variante="secundario" icone="folder-open-outline" desativado={!editor} onPress={() => void escolher(PLANILHAS, false).then((a) => a[0] && setPlanilha(a[0]))} />
            <Campo rotulo="Competência da planilha (AAAA-MM, opcional)" icone="calendar-outline" value={mesPlanilha} onChangeText={setMesPlanilha} autoCapitalize="none" autoCorrect={false} keyboardType="numbers-and-punctuation" ajuda="Vazio = o mês seguinte ao último realizado dela." editable={editor} />
            <Interruptor rotulo="Substituir o que já está gravado" ajuda="Desligado: só preenche o que falta." valor={substPlanilha} aoMudar={setSubstPlanilha} desativado={!editor} />
            <Botao
              titulo="Ler e conferir"
              icone="search-outline"
              desativado={!editor || !planilha || (!!enviando && enviando !== 'planilha')}
              carregando={enviando === 'planilha'}
              onPress={() => {
                if (!planilha) return;
                if (mesPlanilha.trim() && !mesValido(mesPlanilha)) {
                  Alert.alert('Mês inválido', 'Use o formato AAAA-MM, por exemplo 2026-12.');
                  return;
                }
                enviar('planilha', { tipo: 'planilha', arquivo: planilha, competencia_planilha: mesPlanilha.trim(), substituir: substPlanilha });
              }}
            />
          </Secao>

          <Texto variante="titulo3">Últimas importações</Texto>
          {data.importacoes.length ? (
            data.importacoes.map((imp) => <CartaoImportacao key={imp.id} imp={imp} />)
          ) : (
            <Texto variante="legenda" tom="fraco">
              Nada importado ainda.
            </Texto>
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
