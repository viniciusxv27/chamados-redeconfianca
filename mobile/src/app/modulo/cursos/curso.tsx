import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { CampoData, dataDoIso, Interruptor, isoDaData } from '@/components/modulos/mercadinho/formulario';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, EsqueletoDetalhe, EstadoErro, Segmentado, Tela, Texto } from '@/components/ui';
import { useCursoGestao, useSalvarCurso } from '@/hooks/modulos/cursos';
import { mensagemDoErro } from '@/services/api';
import type { CursoGestao, TipoCurso } from '@/services/modulos/cursos';

/** 'MM/AAAA' digitado → 'AAAA-MM' ('' se não der). */
function competenciaIso(texto: string) {
  const m = texto.match(/^(\d{2})\/(\d{4})$/);
  if (!m || Number(m[1]) < 1 || Number(m[1]) > 12) return '';
  return `${m[2]}-${m[1]}`;
}

function mascaraMes(v: string) {
  const d = v.replace(/\D/g, '').slice(0, 6);
  return d.length <= 2 ? d : `${d.slice(0, 2)}/${d.slice(2)}`;
}

/** Publicar ou editar um curso (cursos/curso_form.html): link da Vivo, orientações, prazo e competência. */
export default function FormularioCurso() {
  const { id } = useLocalSearchParams<{ id?: string }>();
  const cursoId = Number(id) || 0;
  const existente = useCursoGestao(cursoId);
  if (cursoId && !existente.data) {
    return (
      <Tela>
        <BarraDetalhe titulo="Curso" />
        <View style={{ padding: 20 }}>{existente.error ? <EstadoErro mensagem={mensagemDoErro(existente.error)} aoTentar={() => void existente.refetch()} /> : <EsqueletoDetalhe />}</View>
      </Tela>
    );
  }
  return <Formulario cursoId={cursoId} c={existente.data} />;
}

function Formulario({ cursoId, c }: { cursoId: number; c: CursoGestao | undefined }) {
  const salvar = useSalvarCurso(cursoId || null);
  const [tipo, setTipo] = useState<TipoCurso>(c?.tipo ?? 'FOCO');
  const [titulo, setTitulo] = useState(c?.titulo ?? '');
  const [link, setLink] = useState(c?.link ?? '');
  const [orientacoes, setOrientacoes] = useState(c?.orientacoes ?? '');
  const [prazo, setPrazo] = useState(() => dataDoIso(c?.prazo));
  const [competencia, setCompetencia] = useState(c?.competencia ? `${c.competencia.slice(5, 7)}/${c.competencia.slice(0, 4)}` : '');
  const [publicado, setPublicado] = useState(c?.publicado ?? true);

  function enviar() {
    if (!titulo.trim()) return Alert.alert('Curso', 'Informe o título.');
    if (!isoDaData(prazo)) return Alert.alert('Curso', 'Informe o prazo (DD/MM/AAAA).');
    if (competencia && !competenciaIso(competencia)) return Alert.alert('Curso', 'A competência é mês/ano (MM/AAAA).');
    salvar.mutate(
      { tipo, titulo: titulo.trim(), link: link.trim(), orientacoes: orientacoes.trim(), prazo: isoDaData(prazo), competencia: competenciaIso(competencia), publicado },
      {
        onSuccess: (r) => {
          const novo = r.curso;
          const botoes = [{ text: 'OK', onPress: () => router.back() }];
          if (!cursoId && novo?.tipo === 'CAPACITACAO') {
            botoes.push({ text: 'Escolher quem faz', onPress: () => router.replace({ pathname: '/modulo/cursos/capacitacao', params: { id: String(novo.id) } } as unknown as Href) });
          }
          Alert.alert('Curso salvo', r.mensagem, botoes);
        },
        onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)),
      },
    );
  }

  return (
    <Tela>
      <BarraDetalhe />
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <ScrollView contentContainerStyle={{ paddingBottom: 60 }} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
          <CabecalhoGrande titulo={cursoId ? 'Editar curso' : 'Novo curso'} subtitulo="Cursos Vivo" />
          <View style={{ paddingHorizontal: 20, gap: 16 }}>
            <Segmentado
              opcoes={[
                { valor: 'FOCO', rotulo: 'Curso Foco (mensal)' },
                { valor: 'CAPACITACAO', rotulo: 'Capacitação inicial' },
              ]}
              valor={tipo}
              aoMudar={setTipo}
            />
            <Texto variante="legenda" tom="suave">
              {tipo === 'FOCO'
                ? 'Vale para todos que estão no escopo do módulo (grupos, setores e pessoas da configuração).'
                : 'Só para quem você marcar em "Quem precisa fazer", depois de salvar.'}
            </Texto>
            <Campo rotulo="Título *" value={titulo} onChangeText={setTitulo} maxLength={200} />
            <Campo rotulo="Link do curso na Vivo" placeholder="https://" autoCapitalize="none" autoCorrect={false} keyboardType="url" value={link} onChangeText={setLink} maxLength={500} />
            <Campo rotulo="Orientações" value={orientacoes} onChangeText={setOrientacoes} multiline />
            <CampoData rotulo="Prazo para mandar o comprovante *" valor={prazo} aoMudar={setPrazo} atalhos={[7, 15, 30]} />
            <Campo
              rotulo="Competência (opcional)"
              placeholder="MM/AAAA"
              keyboardType="number-pad"
              maxLength={7}
              value={competencia}
              onChangeText={(v) => setCompetencia(mascaraMes(v))}
              erro={competencia.length === 7 && !competenciaIso(competencia) ? 'Mês inválido' : null}
            />
            <Interruptor rotulo="Publicado" ajuda="Desligado, fica como rascunho e ninguém é cobrado." valor={publicado} aoMudar={setPublicado} />
            <Botao titulo={cursoId ? 'Salvar alterações' : publicado ? 'Publicar curso' : 'Salvar rascunho'} icone="checkmark" tamanho="lg" carregando={salvar.isPending} onPress={enviar} />
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </Tela>
  );
}
