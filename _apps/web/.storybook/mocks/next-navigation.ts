export function usePathname() {
  return "/ru/user";
}

export function useRouter() {
  return {
    push: () => {},
    replace: () => {},
    prefetch: async () => {},
    back: () => {},
  };
}
