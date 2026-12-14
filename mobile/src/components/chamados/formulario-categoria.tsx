/**
 * Os campos do formulário padronizado da categoria (tickets/formularios.py), como no /tickets/create/ da web:
 * cada tipo com o seu teclado e máscara, "obrigatório só quando…", ajuda, orientações e arquivo por campo.
 */
import { useState } from 'react';
import { View } from 'react-native';

import { BotoesAnexo, escolherArquivos, ListaArquivos, type ArquivoEscolhido } from '@/components/chamados/folha';
import { Campo, Cartao, Chip, Icone, Pressionavel, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { fontes, marca } from '@/constants/theme';
import type { CampoFormulario, FormularioCategoria } from '@/services/tipos';
import { exigido, mascaraDataCampo, mascaraDocumento, mascaraTelefone } from '@/utils/formulario-chamado';

type Props = {
  formulario: FormularioCategoria;
  valores: Record<string, string>;
  arquivos: Record<string, ArquivoEscolhido | undefined>;
  erros: Record<string, string>;
  aoMudar: (chave: string, valor: string) => void;
  aoAnexar: (chave: string, arquivo: ArquivoEscolhido | undefined) => void;
};

export function CamposDaCategoria({ formulario, valores, arquivos, erros, aoMudar, aoAnexar }: Props) {
  const [aberta, setAberta] = useState(false);
  return (
    <View className="gap-4">
      {formulario.orientacoes ? (
        <Cartao style={{ padding: 14, gap: 8 }}>
          <Pressionavel onPress={() => setAberta((a) => !a)} accessibilityLabel={aberta ? 'Fechar as orientações' : 'Ver as orientações'} style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <Icone nome="information-circle-outline" tamanho={18} cor={marca[500]} />
            <Texto variante="corpoForte" className="flex-1">
              Orientações desta categoria
            </Texto>
            <Icone nome={aberta ? 'chevron-up' : 'chevron-down'} tamanho={18} cor={marca[500]} />
          </Pressionavel>
          {aberta ? (
            <Texto variante="legenda" tom="suave" selectable>
              {formulario.orientacoes}
            </Texto>
          ) : null}
        </Cartao>
      ) : null}
      {formulario.campos.map((c) => (
        <UmCampo key={c.chave} campo={c} valores={valores} arquivo={arquivos[c.chave]} erro={erros[`campo_${c.chave}`]} aoMudar={(v) => aoMudar(c.chave, v)} aoAnexar={(a) => aoAnexar(c.chave, a)} />
      ))}
    </View>
  );
}

function UmCampo({ campo, valores, arquivo, erro, aoMudar, aoAnexar }: { campo: CampoFormulario; valores: Record<string, string>; arquivo?: ArquivoEscolhido; erro?: string; aoMudar: (v: string) => void; aoAnexar: (a: ArquivoEscolhido | undefined) => void }) {
  const rotulo = `${campo.rotulo}${exigido(campo, valores) ? ' *' : ''}`;
  const valor = valores[campo.chave] ?? '';
  const comum = { rotulo, value: valor, erro, ajuda: campo.ajuda || undefined };

  switch (campo.tipo) {
    case 'arquivo':
      return (
        <Moldura rotulo={rotulo} ajuda={campo.ajuda} erro={erro}>
          {arquivo ? (
            <ListaArquivos arquivos={[arquivo]} aoRemover={() => aoAnexar(undefined)} />
          ) : (
            <BotoesAnexo aoEscolher={(origem) => void escolherArquivos(origem, { multiplos: false, limite: 1 }).then(([a]) => (a ? aoAnexar(a) : undefined))} />
          )}
        </Moldura>
      );
    case 'selecao': {
      // Poucas opções curtas: à vista. Lista comprida: a folha com busca.
      if (campo.opcoes.length <= 4 && campo.opcoes.every((o) => o.length <= 28)) {
        return (
          <Moldura rotulo={rotulo} ajuda={campo.ajuda} erro={erro}>
            <View className="flex-row flex-wrap gap-2">
              {campo.opcoes.map((o) => (
                <Chip key={o} rotulo={o} ativo={valor === o} onPress={() => aoMudar(valor === o ? '' : o)} />
              ))}
            </View>
          </Moldura>
        );
      }
      const itens = campo.opcoes.map((nome, i) => ({ id: i + 1, nome }));
      return (
        <View className="gap-1">
          <Seletor rotulo={rotulo} placeholder="Escolha" itens={itens} valor={itens.find((i) => i.nome === valor)?.id ?? null} aoEscolher={(id) => aoMudar(campo.opcoes[id - 1] ?? '')} erro={erro} />
          {campo.ajuda ? (
            <Texto variante="legenda" tom="fraco">
              {campo.ajuda}
            </Texto>
          ) : null}
        </View>
      );
    }
    case 'texto_longo':
      return <Campo {...comum} onChangeText={aoMudar} multiline maxLength={10000} />;
    case 'numero':
      return <Campo {...comum} onChangeText={aoMudar} keyboardType="decimal-pad" />;
    case 'moeda':
      return <Campo {...comum} onChangeText={aoMudar} keyboardType="decimal-pad" placeholder="0,00" icone="cash-outline" />;
    case 'data':
      return <Campo {...comum} onChangeText={(t) => aoMudar(mascaraDataCampo(t))} keyboardType="number-pad" placeholder="DD/MM/AAAA" icone="calendar-outline" />;
    case 'cpf_cnpj':
      return <Campo {...comum} onChangeText={(t) => aoMudar(mascaraDocumento(t))} placeholder="CPF ou CNPJ" autoCapitalize="characters" autoCorrect={false} />;
    case 'email':
      return <Campo {...comum} onChangeText={aoMudar} keyboardType="email-address" autoCapitalize="none" autoCorrect={false} />;
    case 'telefone':
      return <Campo {...comum} onChangeText={(t) => aoMudar(mascaraTelefone(t))} keyboardType="phone-pad" placeholder="(27) 99999-9999" />;
    default:
      return <Campo {...comum} onChangeText={aoMudar} maxLength={1000} />;
  }
}

function Moldura({ rotulo, ajuda, erro, children }: { rotulo: string; ajuda?: string; erro?: string; children: React.ReactNode }) {
  return (
    <View style={{ gap: 8 }}>
      <Texto variante="legenda" tom="suave" style={{ fontFamily: fontes.seminegrito, fontSize: 14 }}>
        {rotulo}
      </Texto>
      {children}
      {erro || ajuda ? (
        <Texto variante="legenda" tom={erro ? 'perigo' : 'fraco'}>
          {erro ?? ajuda}
        </Texto>
      ) : null}
    </View>
  );
}
