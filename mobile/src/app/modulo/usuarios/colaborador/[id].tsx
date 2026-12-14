/**
 * Ficha do colaborador (o que o nome clicável abre) — /users/colaborador/<id>/ da web, com o mesmo recorte:
 * qualquer um vê foto, nome, cargo, setores e e-mail corporativo; a própria pessoa e o gestor dela veem contato,
 * admissão, contrato e situação; quem gere usuários vê a hierarquia e abre o cadastro ou a edição.
 */
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { Linking, View } from 'react-native';

import { LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { dataCurta } from '@/components/modulos/usuarios/pecas';
import { Avatar, Botao, Cartao, Icone, Selo, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useFichaColaborador } from '@/hooks/modulos/usuarios';
import { useCores } from '@/providers/tema';
import type { FichaColaborador } from '@/services/modulos/usuarios';

export default function Colaborador() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data, isPending, error, refetch, isRefetching } = useFichaColaborador(Number(id) || 0);
  return (
    <TelaModulo titulo="Colaborador" carregando={isPending} erro={error} aoAtualizar={() => void refetch()} atualizando={isRefetching} esqueleto="detalhe">
      {data ? <Ficha f={data} /> : null}
    </TelaModulo>
  );
}

function Ficha({ f }: { f: FichaColaborador }) {
  const cores = useCores();
  const e = f.equipe;
  const digitos = (e?.telefone ?? '').replace(/\D/g, '');
  const situacao = e ? [e.situacao_nome, e.ferias_ate ? `até ${dataCurta(e.ferias_ate)}` : null, e.volta_em ? `volta ${dataCurta(e.volta_em)}` : null].filter(Boolean).join(' · ') : '';
  return (
    <>
      <Cartao style={{ padding: 20, alignItems: 'center', gap: 10 }}>
        <View style={{ opacity: f.inativo ? 0.6 : 1 }}>
          <Avatar nome={f.nome} foto={f.foto} tamanho={88} />
        </View>
        <Texto variante="titulo2" className="text-center" selectable>
          {f.nome}
        </Texto>
        {f.cargo || !f.inativo ? (
          <Texto tom="suave" className="text-center">
            {f.cargo ?? 'Cargo não informado'}
          </Texto>
        ) : null}
        {f.setores.length ? (
          <View className="flex-row flex-wrap justify-center gap-2">
            {f.setores.map((s, i) => (
              <Selo key={s} texto={s} cor={i === 0 ? marca[600] : cores.texto3} ponto={false} />
            ))}
          </View>
        ) : null}
        {f.inativo ? (
          <View className="flex-row items-center gap-2">
            <Icone nome="person-remove-outline" tamanho={16} cor={cores.texto3} />
            <Texto variante="legenda" tom="suave">
              {f.gestao ? `Cadastro inativo${f.desligado_em ? ` · desligado em ${dataCurta(f.desligado_em)}` : ''}.` : 'Não faz mais parte da equipe.'}
            </Texto>
          </View>
        ) : null}
      </Cartao>

      {f.email || e || f.gestao ? (
        <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
          {f.email || e ? <LinhaValor rotulo="E-mail" valor={f.email ?? '—'} /> : null}
          {e ? (
            <>
              <LinhaValor rotulo="Telefone" valor={e.telefone ?? '—'} />
              <LinhaValor rotulo="Admissão" valor={e.admissao ? `${dataCurta(e.admissao)}${e.tempo_de_casa ? ` · ${e.tempo_de_casa} de casa` : ''}` : '—'} />
              <LinhaValor rotulo="Aniversário" valor={e.aniversario ?? '—'} />
              <LinhaValor rotulo="Contrato" valor={e.contrato ?? '—'} />
              <LinhaValor rotulo="Empresa" valor={e.empresa ?? '—'} />
              <LinhaValor rotulo="Situação" valor={situacao} />
              {e.pdv ? <LinhaValor rotulo="PDV" valor={e.pdv} /> : null}
            </>
          ) : null}
          {f.gestao ? <LinhaValor rotulo="Hierarquia no portal" valor={f.gestao.hierarquia_nome} /> : null}
        </Cartao>
      ) : null}

      <View className="gap-2">
        {digitos && !f.sou_eu ? <Botao titulo="Ligar" icone="call-outline" variante="secundario" onPress={() => void Linking.openURL(`tel:${digitos}`)} /> : null}
        {e?.whatsapp && !f.sou_eu ? <Botao titulo="WhatsApp" icone="logo-whatsapp" variante="secundario" onPress={() => void Linking.openURL(`https://wa.me/${e.whatsapp}`)} /> : null}
        {f.email && !f.sou_eu ? <Botao titulo="Enviar e-mail" icone="mail-outline" variante="secundario" onPress={() => void Linking.openURL(`mailto:${f.email}`)} /> : null}
        {f.sou_eu ? <Botao titulo="Meu perfil" icone="person-outline" onPress={() => router.push('/perfil' as Href)} /> : null}
        {f.gestao?.abre_cadastro ? <Botao titulo="Cadastro completo" icone="id-card-outline" onPress={() => router.push(`/modulo/usuarios/${f.id}` as Href)} /> : null}
        {f.gestao?.pode_editar ? <Botao titulo="Editar" icone="create-outline" variante="secundario" onPress={() => router.push(`/modulo/usuarios/editar/${f.id}` as Href)} /> : null}
      </View>

      {!f.gestao ? (
        <Texto variante="legenda" tom="fraco" className="text-center">
          Você vê só os dados liberados para o seu nível de acesso.
        </Texto>
      ) : null}
    </>
  );
}
