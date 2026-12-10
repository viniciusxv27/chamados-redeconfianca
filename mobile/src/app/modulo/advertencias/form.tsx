/**
 * Nova advertência ou editar (?id=) — o formulário de /advertencias/nova/ e /advertencias/<id>/editar/ da web.
 * Nome, loja e filial vêm do cadastro do colaborador. O status nunca é "Cancelada" aqui: cancelar tem botão
 * próprio, com motivo, no detalhe. Na nova dá para abrir o chamado para o DP e já anexar os documentos.
 */
import * as DocumentPicker from 'expo-document-picker';
import { router, useLocalSearchParams, type Href } from 'expo-router';
import { useState } from 'react';
import { Alert, Switch, View } from 'react-native';

import { VERMELHO_ADV } from '@/components/modulos/advertencias/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { CampoData, dataDoIso, EscolhaEmChips, isoDaData } from '@/components/modulos/ponto/campos';
import { Botao, Campo, Cartao, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAdvertencia, useEditarAdvertencia, useFormularioAdv, useNovaAdvertencia } from '@/hooks/modulos/advertencias';
import { mensagemDoErro } from '@/services/api';
import type { ArquivoEscolhido, CamposAdv, FormularioAdv } from '@/services/modulos/advertencias';

type Datas = { ocorrencia: string; prevista: string; verbal: string };

const INICIAL: CamposAdv = {
  adv_colaborador: null,
  adv_motivo: '',
  adv_motivo_outro: '',
  adv_relato: '',
  adv_data_ocorrencia: '',
  adv_data_prevista: '',
  adv_verbal_anterior: false,
  adv_verbal_data: '',
  adv_verbal_obs: '',
  status: 'SOLICITADA',
  observacao: '',
  abrir_chamado: false,
};

const TIPOS_ARQUIVO = ['application/pdf', 'image/jpeg', 'image/png', 'application/msword', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'];

export default function FormularioAdvertencia() {
  const params = useLocalSearchParams<{ id?: string }>();
  const id = Number(params.id) || 0;
  const editando = id > 0;
  const atual = useAdvertencia(id);
  const form = useFormularioAdv(editando ? (atual.data?.colaborador_id ?? null) : null);
  const a = atual.data;
  const pronto = form.data && (!editando || a);
  return (
    <TelaModulo
      titulo={editando ? `Editar advertência nº ${id}` : 'Nova advertência'}
      subtitulo="Nome, loja e filial vêm do cadastro"
      carregando={form.isPending || (editando && atual.isPending)}
      erro={form.isError ? form.error : atual.isError ? atual.error : undefined}
      aoAtualizar={() => void form.refetch()}
      esqueleto="detalhe">
      {pronto && form.data ? (
        <Editor
          id={id}
          opcoes={form.data}
          cancelada={!!a && a.status === 'CANCELADA'}
          inicial={
            a
              ? {
                  adv_colaborador: a.colaborador_id,
                  adv_motivo: a.motivo,
                  adv_motivo_outro: a.motivo_outro ?? '',
                  adv_relato: a.relato ?? '',
                  adv_data_ocorrencia: a.data_ocorrencia ?? '',
                  adv_data_prevista: a.data_prevista ?? '',
                  adv_verbal_anterior: a.verbal_anterior,
                  adv_verbal_data: a.verbal_data ?? '',
                  adv_verbal_obs: a.verbal_obs ?? '',
                  status: a.status,
                  observacao: a.observacao ?? '',
                }
              : INICIAL
          }
        />
      ) : null}
    </TelaModulo>
  );
}

function Editor({ id, opcoes, inicial, cancelada }: { id: number; opcoes: FormularioAdv; inicial: CamposAdv; cancelada: boolean }) {
  const editando = id > 0;
  const nova = useNovaAdvertencia();
  const editar = useEditarAdvertencia(id);
  const [c, setC] = useState<CamposAdv>(inicial);
  const [datas, setDatas] = useState<Datas>({
    ocorrencia: dataDoIso(inicial.adv_data_ocorrencia),
    prevista: dataDoIso(inicial.adv_data_prevista),
    verbal: dataDoIso(inicial.adv_verbal_data),
  });
  const [arquivos, setArquivos] = useState<{
    documento: ArquivoEscolhido | null;
    assinado: ArquivoEscolhido | null;
  }>({ documento: null, assinado: null });
  const [erro, setErro] = useState('');

  const mudar = <K extends keyof CamposAdv>(campo: K, valor: CamposAdv[K]) => setC((x) => ({ ...x, [campo]: valor }));
  const opcoesStatus = opcoes.status.filter((s) => s.valor !== 'CANCELADA');

  async function escolher(tipo: 'documento' | 'assinado') {
    const r = await DocumentPicker.getDocumentAsync({
      copyToCacheDirectory: true,
      type: TIPOS_ARQUIVO,
    });
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    setArquivos((x) => ({
      ...x,
      [tipo]: { uri: a.uri, name: a.name, mimeType: a.mimeType },
    }));
  }

  function salvar() {
    setErro('');
    if (!c.adv_colaborador) return setErro('Escolha o colaborador.');
    if (!c.adv_motivo) return setErro('Escolha o motivo.');
    if (c.adv_motivo === 'OUTRO' && !c.adv_motivo_outro.trim()) return setErro('Descreva o motivo (opção "Outro").');
    for (const [rotulo, texto] of [
      ['Data da ocorrência', datas.ocorrencia],
      ['Data prevista de aplicação', datas.prevista],
      ['Data da advertência verbal', c.adv_verbal_anterior ? datas.verbal : ''],
    ] as const) {
      if (texto && !isoDaData(texto)) return setErro(`${rotulo}: use DD/MM/AAAA.`);
    }
    const campos: CamposAdv = {
      ...c,
      adv_data_ocorrencia: isoDaData(datas.ocorrencia),
      adv_data_prevista: isoDaData(datas.prevista),
      adv_verbal_data: c.adv_verbal_anterior ? isoDaData(datas.verbal) : '',
      // Cancelada continua cancelada: o formulário não muda esse status (como na web).
      status: cancelada ? 'CANCELADA' : c.status,
    };
    const fim = (r: { mensagem: string; advertencia: { id: number } }) => {
      Alert.alert('Advertências', r.mensagem);
      if (editando) router.back();
      else router.replace(`/modulo/advertencias/${r.advertencia.id}` as Href);
    };
    if (editando)
      editar.mutate(campos, {
        onSuccess: fim,
        onError: (e) => setErro(mensagemDoErro(e)),
      });
    else nova.mutate({ campos, documento: arquivos.documento, assinado: arquivos.assinado }, { onSuccess: fim, onError: (e) => setErro(mensagemDoErro(e)) });
  }

  return (
    <>
      <Seletor
        rotulo="Colaborador"
        placeholder="Escolha o colaborador"
        itens={opcoes.colaboradores.map((p) => ({
          id: p.id,
          nome: p.nome,
          detalhe: p.detalhe ?? undefined,
        }))}
        valor={c.adv_colaborador}
        aoEscolher={(v) => mudar('adv_colaborador', v)}
      />
      <EscolhaEmChips rotulo="Motivo" opcoes={opcoes.motivos} valor={c.adv_motivo} aoEscolher={(v) => mudar('adv_motivo', v)} />
      {c.adv_motivo === 'OUTRO' ? <Campo rotulo="Qual motivo" value={c.adv_motivo_outro} onChangeText={(v) => mudar('adv_motivo_outro', v)} maxLength={255} /> : null}
      <CampoData rotulo="Data da ocorrência" valor={datas.ocorrencia} aoMudar={(v) => setDatas((d) => ({ ...d, ocorrencia: v }))} />
      <CampoData rotulo="Data prevista de aplicação" valor={datas.prevista} aoMudar={(v) => setDatas((d) => ({ ...d, prevista: v }))} atalhos={false} />

      <Cartao style={{ padding: 14, gap: 10 }}>
        <View className="flex-row items-center gap-3">
          <Texto variante="corpoForte" className="flex-1">
            Teve advertência verbal antes?
          </Texto>
          <Switch value={c.adv_verbal_anterior} onValueChange={(v) => mudar('adv_verbal_anterior', v)} trackColor={{ true: VERMELHO_ADV }} />
        </View>
        {c.adv_verbal_anterior ? (
          <>
            <CampoData rotulo="Data da advertência verbal" valor={datas.verbal} aoMudar={(v) => setDatas((d) => ({ ...d, verbal: v }))} atalhos={false} />
            <Campo rotulo="Sobre a advertência verbal" value={c.adv_verbal_obs} onChangeText={(v) => mudar('adv_verbal_obs', v)} maxLength={255} />
          </>
        ) : null}
      </Cartao>

      <Campo rotulo="Relato" value={c.adv_relato} onChangeText={(v) => mudar('adv_relato', v)} multiline />
      {cancelada ? (
        <Texto variante="legenda" tom="suave">
          Esta advertência está cancelada: para reativar, use o botão no detalhe.
        </Texto>
      ) : (
        <EscolhaEmChips rotulo="Status" opcoes={opcoesStatus} valor={c.status} aoEscolher={(v) => mudar('status', v)} />
      )}
      <Campo rotulo="Observação do DP" value={c.observacao} onChangeText={(v) => mudar('observacao', v)} multiline />

      {!editando ? (
        <Cartao style={{ padding: 14, gap: 12 }}>
          <View className="flex-row items-center gap-3">
            <View className="flex-1">
              <Texto variante="corpoForte">Abrir chamado para o DP</Texto>
              <Texto variante="legenda" tom="fraco">
                Categoria “Relações Trabalhistas - Aplicação de Medidas Disciplinares”, já ligada à advertência.
              </Texto>
            </View>
            <Switch value={!!c.abrir_chamado} onValueChange={(v) => mudar('abrir_chamado', v)} trackColor={{ true: VERMELHO_ADV }} />
          </View>
          {(['documento', 'assinado'] as const).map((tipo) => (
            <Botao
              key={tipo}
              titulo={arquivos[tipo] ? arquivos[tipo]!.name : tipo === 'documento' ? 'Documento para assinatura (opcional)' : 'Advertência assinada (opcional)'}
              icone={arquivos[tipo] ? 'document-attach-outline' : 'attach-outline'}
              variante="secundario"
              tamanho="sm"
              onPress={() => void escolher(tipo)}
            />
          ))}
          <Texto variante="legenda" tom="fraco">
            PDF, imagem (JPG/PNG) ou Word, até 15 MB.
          </Texto>
        </Cartao>
      ) : null}

      {erro ? (
        <Texto variante="legenda" tom="perigo">
          {erro}
        </Texto>
      ) : null}
      <Botao titulo={editando ? 'Salvar alterações' : 'Registrar advertência'} icone="save-outline" carregando={nova.isPending || editar.isPending} onPress={salvar} />
    </>
  );
}
