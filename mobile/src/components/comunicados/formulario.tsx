/**
 * Formulário de comunicado (novo e editar) — os campos de /communications/create/ e /edit/ da web:
 * título (e cor), mensagem, para quem (todos, pessoas, grupos de comunicação), fixado, popup,
 * leitura obrigatória e anexos (imagem, vídeo e PDF; só na criação, como na web).
 */
import { Alert, View } from 'react-native';

import { EscolherPessoas } from '@/components/chamados/escolher-pessoas';
import { Alternar, BotoesAnexo, ListaArquivos, type ArquivoEscolhido } from '@/components/chamados/folha';
import { Campo, Chip, Pressionavel, Segmentado, Texto } from '@/components/ui';
import { raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { Pessoa } from '@/services/tipos';

/** Limites da web (communications.views.LIMITE_DO_ANEXO): Word/Excel desde 09/12/2026. */
export const LIMITE_MB = { imagem: 20, video: 100, pdf: 30, documento: 20 } as const;
export const TEXTO_LIMITES = 'Anexos: imagem até 20 MB, vídeo até 100 MB, PDF até 30 MB, Word e Excel até 20 MB';

/** imagem | video | pdf | documento (Word/Excel/CSV), pelo tipo e pela extensão do arquivo. */
export function tipoDoAnexo(a: { tipo: string; nome: string }): keyof typeof LIMITE_MB {
  const ext = (a.nome.split('.').pop() ?? '').toLowerCase();
  if (a.tipo.startsWith('video/')) return 'video';
  if (a.tipo.includes('pdf') || ext === 'pdf') return 'pdf';
  if (['doc', 'docx', 'xls', 'xlsx', 'csv'].includes(ext) || /word|excel|spreadsheet|csv/.test(a.tipo)) return 'documento';
  return 'imagem';
}

/** Recusa o que passa do limite (avisa) e devolve o que pode ir. */
export function dentroDoLimite<T extends ArquivoEscolhido>(novos: T[]) {
  const recusados = novos.filter((a) => (a.tamanho ?? 0) > LIMITE_MB[tipoDoAnexo(a)] * 1024 * 1024);
  if (recusados.length) Alert.alert('Arquivo grande demais', `${TEXTO_LIMITES}.`);
  return novos.filter((a) => !recusados.includes(a));
}

export type ValoresComunicado = {
  titulo: string;
  texto: string;
  corTitulo: string;
  publico: 'todos' | 'pessoas' | 'grupos';
  pessoas: Pessoa[];
  grupos: number[];
  fixado: boolean;
  popup: boolean;
  obrigatorio: boolean;
  anexos: ArquivoEscolhido[];
};

export const VALORES_VAZIOS: ValoresComunicado = {
  titulo: '',
  texto: '',
  corTitulo: '',
  publico: 'pessoas',
  pessoas: [],
  grupos: [],
  fixado: false,
  popup: false,
  obrigatorio: false,
  anexos: [],
};

// Cores rápidas para o título (a web tem um seletor de cor livre; aqui, as mais usadas).
const CORES = ['', '#FF6B35', '#E74C3C', '#2563EB', '#16A34A', '#7C3AED', '#111827'];

export function FormularioComunicado({
  valores,
  aoMudar,
  grupos,
  edicao = false,
  aoEscolherAnexo,
  erros = {},
}: {
  valores: ValoresComunicado;
  aoMudar: (v: Partial<ValoresComunicado>) => void;
  grupos: { id: number; nome: string; membros: number }[];
  edicao?: boolean;
  aoEscolherAnexo?: (origem: 'camera' | 'fotos' | 'arquivo') => void;
  erros?: Record<string, string>;
}) {
  const cores = useCores();
  return (
    <View style={{ gap: 18 }}>
      <Campo rotulo="Título" placeholder="Assunto do comunicado" value={valores.titulo} onChangeText={(titulo) => aoMudar({ titulo })} maxLength={200} erro={erros.titulo} />
      <View style={{ gap: 8 }}>
        <Texto variante="legenda" tom="suave">
          Cor do título
        </Texto>
        <View className="flex-row gap-3">
          {CORES.map((c) => {
            const ativa = valores.corTitulo === c;
            return (
              <Pressionavel
                key={c || 'padrao'}
                onPress={() => aoMudar({ corTitulo: c })}
                accessibilityLabel={c ? `Cor ${c}` : 'Cor padrão'}
                accessibilityState={{ selected: ativa }}
                style={{ width: 32, height: 32, borderRadius: 16, backgroundColor: c || cores.superficie3, borderWidth: ativa ? 3 : 1, borderColor: ativa ? cores.texto : cores.borda }}>
                <View />
              </Pressionavel>
            );
          })}
        </View>
      </View>
      <Campo rotulo="Mensagem" placeholder="Escreva o comunicado. Linha em branco separa parágrafos." value={valores.texto} onChangeText={(texto) => aoMudar({ texto })} multiline erro={erros.texto} />

      <View style={{ gap: 10 }}>
        <Texto variante="legenda" tom="suave">
          Para quem
        </Texto>
        <Segmentado
          opcoes={
            edicao
              ? [
                  { valor: 'todos', rotulo: 'Todos' },
                  { valor: 'pessoas', rotulo: 'Pessoas' },
                ]
              : [
                  { valor: 'todos', rotulo: 'Todos' },
                  { valor: 'pessoas', rotulo: 'Pessoas' },
                  { valor: 'grupos', rotulo: 'Grupos' },
                ]
          }
          valor={valores.publico}
          aoMudar={(publico) => aoMudar({ publico })}
        />
        {valores.publico === 'todos' ? (
          <Texto variante="legenda" tom="fraco">
            Vai para a rede inteira (e o aviso no WhatsApp também).
          </Texto>
        ) : null}
        {valores.publico === 'pessoas' ? <EscolherPessoas escolhidas={valores.pessoas} aoMudar={(pessoas) => aoMudar({ pessoas })} /> : null}
        {valores.publico === 'grupos' ? (
          <View className="flex-row flex-wrap gap-2">
            {grupos.map((g) => {
              const ativo = valores.grupos.includes(g.id);
              return (
                <Chip
                  key={g.id}
                  rotulo={`${g.nome} (${g.membros})`}
                  ativo={ativo}
                  onPress={() => aoMudar({ grupos: ativo ? valores.grupos.filter((x) => x !== g.id) : [...valores.grupos, g.id] })}
                />
              );
            })}
            {!grupos.length ? <Texto tom="fraco">Nenhum grupo de comunicação ativo.</Texto> : null}
          </View>
        ) : null}
        {erros.publico ? (
          <Texto variante="legenda" tom="perigo">
            {erros.publico}
          </Texto>
        ) : null}
      </View>

      <View style={{ borderRadius: raios.md, backgroundColor: cores.superficie, paddingHorizontal: 14, paddingVertical: 6 }}>
        <Alternar rotulo="Fixar no topo" ajuda="Aparece em destaque na home." valor={valores.fixado} aoMudar={(fixado) => aoMudar({ fixado })} />
        <Alternar rotulo="Leitura obrigatória" ajuda="Cobra o “Estou ciente” de quem recebe." valor={valores.obrigatorio} aoMudar={(obrigatorio) => aoMudar({ obrigatorio })} />
        <Alternar rotulo="Mostrar como popup" ajuda="Com anexo, o portal não mostra como popup." valor={valores.popup} aoMudar={(popup) => aoMudar({ popup })} />
      </View>

      {!edicao && aoEscolherAnexo ? (
        <View style={{ gap: 8 }}>
          <Texto variante="legenda" tom="suave">
            {TEXTO_LIMITES}
          </Texto>
          <ListaArquivos arquivos={valores.anexos} aoRemover={(i) => aoMudar({ anexos: valores.anexos.filter((_, j) => j !== i) })} />
          <BotoesAnexo aoEscolher={aoEscolherAnexo} videos />
        </View>
      ) : null}
    </View>
  );
}
