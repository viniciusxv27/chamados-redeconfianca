/** Hooks do Assistente (TanStack Query sobre src/services/modulos/assistente.ts) e a conversa transmitida. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';

import { mensagemDoErro } from '@/services/api';
import { assistente, type Conexao, type EstadoAssistente } from '@/services/modulos/assistente';

export const chavesAssistente = {
  tudo: ['m', 'assistente'] as const,
  estado: ['m', 'assistente', 'estado'] as const,
  documentos: ['m', 'assistente', 'documentos'] as const,
  documento: (id: number) => ['m', 'assistente', 'documento', id] as const,
};

export function useEstadoAssistente() {
  return useQuery({ queryKey: chavesAssistente.estado, queryFn: assistente.estado });
}

export function useDocumentosAssistente() {
  return useQuery({ queryKey: chavesAssistente.documentos, queryFn: assistente.documentos });
}

export function useDocumentoAssistente(id: number) {
  return useQuery({ queryKey: chavesAssistente.documento(id), queryFn: () => assistente.documento(id), enabled: id > 0, staleTime: 0 });
}

export function useExcluirDocumento() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: (id: number) => assistente.excluirDocumento(id), onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesAssistente.tudo }) });
}

export function useLimparConversa() {
  const cliente = useQueryClient();
  return useMutation({ mutationFn: () => assistente.limpar(), onSuccess: () => void cliente.invalidateQueries({ queryKey: chavesAssistente.estado }) });
}

/** Ações da chave (pessoal e da empresa): a resposta já traz a conexão nova. */
export function useChaveClaude() {
  const cliente = useQueryClient();
  const aoTerminar = (r: { conexao: Conexao }) => {
    cliente.setQueryData<EstadoAssistente>(chavesAssistente.estado, (e) => (e ? { ...e, conexao: r.conexao } : e));
    void cliente.invalidateQueries({ queryKey: chavesAssistente.estado });
  };
  return useMutation({
    mutationFn: (acao: { tipo: 'conectar' | 'empresa_salvar'; api_key: string; modelo: string } | { tipo: 'desconectar' | 'testar' | 'empresa_remover' | 'empresa_testar' }) => {
      switch (acao.tipo) {
        case 'conectar':
          return assistente.conectar(acao.api_key, acao.modelo);
        case 'empresa_salvar':
          return assistente.empresaSalvar(acao.api_key, acao.modelo);
        case 'desconectar':
          return assistente.desconectar();
        case 'testar':
          return assistente.testar();
        case 'empresa_remover':
          return assistente.empresaRemover();
        default:
          return assistente.empresaTestar();
      }
    },
    onSuccess: aoTerminar,
  });
}

/**
 * A pergunta em andamento: o que ele está consultando ("Consultando o ponto"), o texto chegando aos
 * poucos e, no fim, a conversa recarregada do portal (as duas falas já ficam gravadas lá).
 */
export function useConversa() {
  const cliente = useQueryClient();
  const [pergunta, setPergunta] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [parcial, setParcial] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const cancelar = useRef<AbortController | null>(null);

  useEffect(() => () => cancelar.current?.abort(), []);

  const enviar = useCallback(
    async (mensagem: string) => {
      const texto = mensagem.trim();
      if (!texto || pergunta) return;
      setPergunta(texto);
      setStatus('Pensando');
      setParcial('');
      setErro(null);
      const controle = new AbortController();
      cancelar.current = controle;
      try {
        await assistente.enviarTransmitindo(
          texto,
          (e) => {
            if (e.tipo === 'status') {
              setStatus(e.texto);
            } else if (e.tipo === 'texto') {
              setStatus(null);
              setParcial((p) => p + e.delta);
            } else if (e.tipo === 'limpar') {
              setParcial('');
            } else if (e.tipo === 'fim') {
              setStatus(null);
              setParcial(e.resposta);
            } else if (e.tipo === 'erro') {
              setStatus(null);
              setErro(e.erro);
            }
          },
          controle.signal,
        );
        await cliente.invalidateQueries({ queryKey: chavesAssistente.estado });
        setPergunta(null);
        setParcial('');
      } catch (e) {
        setErro(mensagemDoErro(e));
        setStatus(null);
        void cliente.invalidateQueries({ queryKey: chavesAssistente.estado });
      } finally {
        cancelar.current = null;
      }
    },
    [cliente, pergunta],
  );

  /** Tira a pergunta que falhou da tela (a fala da pessoa fica gravada no portal mesmo assim). */
  const dispensarErro = useCallback(() => {
    setErro(null);
    setPergunta(null);
    setParcial('');
  }, []);

  return { enviar, pergunta, status, parcial, erro, dispensarErro, ocupado: !!pergunta && !erro };
}
