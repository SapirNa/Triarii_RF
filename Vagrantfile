Vagrant.configure("2") do |config|
  config.vm.box = "bento/ubuntu-24.04"
  config.vm.hostname = "rf-alert-manager"

  # The VM runs published images, so it does not need the source tree.
  config.vm.synced_folder ".", "/vagrant", disabled: true

  config.vm.provider "virtualbox" do |vb|
    vb.name = "rf-alert-manager"
    vb.cpus = 2
    vb.memory = ENV.fetch("VM_MEMORY_MB", "2048").to_i
  end

  config.vm.provision "shell", path: "infra/provision.sh"
end
